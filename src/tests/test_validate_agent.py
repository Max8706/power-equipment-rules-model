"""单元测试：validate_agent（无 LLM 调用）。"""
import sqlite3
from pathlib import Path

from src.pipeline.init_db import init_db
from src.pipeline.validate_agent import (
    LOW_CONF_THRESHOLD,
    ValidationResult,
    check_turtle_structure,
    validate_all,
    validate_result,
)

_GOOD_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;
    :thresholdAttentionValue 150.0 ;
    :unit "uL/L" ;
    bdt:evidenceURI "doc://DL-T722-2014/table1"^^xsd:anyURI ;
    bdt:confidence 0.92 .\
"""

_NO_EVIDENCE_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;
    :thresholdAttentionValue 150.0 ;
    bdt:confidence 0.92 .\
"""

_LOW_CONF_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;
    bdt:evidenceURI "doc://DL-T722-2014/table1"^^xsd:anyURI ;
    bdt:confidence 0.45 .\
"""


def _setup(tmp_path: Path):
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://DL-T722-2014/table1", "monitoring_qty", _GOOD_TURTLE, 1, 0.92, "valid"),
    )
    conn.commit()
    result_id = conn.execute("SELECT result_id FROM extraction_results").fetchone()[0]
    conn.close()
    return db, result_id


def test_check_structure_good_turtle():
    r = check_turtle_structure(_GOOD_TURTLE)
    assert r.has_evidence_uri is True
    assert r.has_confidence is True
    assert r.needs_arb is False


def test_check_structure_missing_evidence_uri():
    r = check_turtle_structure(_NO_EVIDENCE_TURTLE)
    assert r.has_evidence_uri is False
    assert r.needs_arb is True


def test_check_structure_low_confidence():
    r = check_turtle_structure(_LOW_CONF_TURTLE)
    assert r.has_confidence is True
    assert r.needs_arb is True


def test_low_conf_threshold_value():
    assert LOW_CONF_THRESHOLD == 0.7


def test_validate_result_writes_db(tmp_path):
    db, result_id = _setup(tmp_path)
    validate_result(db, result_id, _GOOD_TURTLE)
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT has_evidence_uri, needs_arb FROM validation_results WHERE result_id=?",
        (result_id,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == 1
    assert row[1] == 0


def test_validate_all_returns_summary(tmp_path):
    db, _ = _setup(tmp_path)
    summary = validate_all(db)
    assert summary["total"] == 1
    assert summary["needs_arb"] == 0
    assert summary["clean"] == 1
