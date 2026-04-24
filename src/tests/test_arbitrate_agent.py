"""单元测试：arbitrate_agent（mock LLM，不消耗 token）。"""
import sqlite3
from pathlib import Path

from src.pipeline.init_db import init_db
from src.pipeline.arbitrate_agent import (
    ArbitrationDecision,
    arbitrate_all,
    arbitrate_one,
    parse_arb_response,
    render_arb_prompt,
)

_FLAGGED_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;
    :thresholdAttentionValue 150.0 ;
    bdt:confidence 0.55 .\
"""

_LLM_ACCEPT = "DECISION: accept\nNOTE: 内容正确，置信度低是因为文本表述间接\nTURTLE:\n" + _FLAGGED_TURTLE
_LLM_REJECT = "DECISION: reject\nNOTE: 数值无法从文本中确认\nTURTLE:"
_LLM_REPAIR = (
    "DECISION: repair\nNOTE: 补充了 evidenceURI\nTURTLE:\n"
    "@prefix inst: <urn:substation:instance:> .\n"
    "@prefix : <urn:substation:ontology:> .\n"
    "@prefix owl: <http://www.w3.org/2002/07/owl#> .\n"
    "@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n"
    "@prefix bdt: <https://dtwin.local/ns/base#> .\n\n"
    "inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;\n"
    "    :thresholdAttentionValue 150.0 ;\n"
    '    bdt:evidenceURI "doc://DL-T722-2014/table1"^^xsd:anyURI ;\n'
    "    bdt:confidence 0.85 .\n"
)


def test_render_arb_prompt_contains_turtle():
    _, user = render_arb_prompt("doc://test/s1", _FLAGGED_TURTLE, "低置信度")
    assert _FLAGGED_TURTLE[:30] in user
    assert "doc://test/s1" in user


def test_parse_accept():
    d = parse_arb_response(_LLM_ACCEPT, _FLAGGED_TURTLE)
    assert d.decision == "accept"
    assert d.final_turtle == _FLAGGED_TURTLE


def test_parse_reject():
    d = parse_arb_response(_LLM_REJECT, _FLAGGED_TURTLE)
    assert d.decision == "reject"
    assert d.final_turtle == ""


def test_parse_repair():
    d = parse_arb_response(_LLM_REPAIR, _FLAGGED_TURTLE)
    assert d.decision == "repair"
    assert "bdt:evidenceURI" in d.final_turtle


def test_parse_invalid_response_defaults_reject():
    d = parse_arb_response("random text without DECISION:", _FLAGGED_TURTLE)
    assert d.decision == "reject"


def _make_flagged_db(tmp_path: Path):
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://test/s1", "monitoring_qty", _FLAGGED_TURTLE, 1, 0.55, "valid"),
    )
    r_id = conn.execute("SELECT result_id FROM extraction_results").fetchone()[0]
    conn.execute(
        "INSERT INTO validation_results (result_id, has_evidence_uri, has_confidence, needs_arb)"
        " VALUES (?,?,?,?)",
        (r_id, 0, 1, 1),
    )
    conn.commit()
    conn.close()
    return db, r_id


def test_arbitrate_one_accept_updates_db(tmp_path):
    db, r_id = _make_flagged_db(tmp_path)

    def fake_llm(system, user):
        return _LLM_ACCEPT

    arbitrate_one(db, r_id, _FLAGGED_TURTLE, "doc://test/s1", "低置信度", llm_caller=fake_llm)

    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT arb_decision FROM validation_results WHERE result_id=?", (r_id,)
    ).fetchone()
    conn.close()
    assert row[0] == "accept"


def test_arbitrate_all_returns_counts(tmp_path):
    db, _ = _make_flagged_db(tmp_path)

    def fake_llm(system, user):
        return _LLM_ACCEPT

    summary = arbitrate_all(db, llm_caller=fake_llm)
    assert summary["flagged"] == 1
    assert summary["accepted"] + summary["rejected"] + summary["repaired"] == 1
