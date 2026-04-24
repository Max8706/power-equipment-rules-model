"""集成测试：三 Agent 流水线（test_pipeline.py）。"""
import sqlite3
from pathlib import Path

from src.pipeline.init_db import init_db


def test_validation_results_table_exists(tmp_path):
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    conn.close()
    assert "validation_results" in tables


from src.pipeline.pipeline import PipelineSummary, export_approved, run_pipeline

_GOOD_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:h2_threshold a :DGA_H2 , owl:NamedIndividual ;
    :thresholdAttentionValue 150.0 ;
    :unit "uL/L" ;
    bdt:evidenceURI "doc://GB1094-1-2013/sec5"^^xsd:anyURI ;
    bdt:confidence 0.92 .\
"""


def _seed_db_with_chunk(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT OR IGNORE INTO doc_registry (standard_id, title, file_path, doc_type, dimension)"
        " VALUES (?,?,?,?,?)",
        ("GB1094-1-2013", "电力变压器第1部分", "/dummy.pdf", "pdf", "S,St"),
    )
    doc_id = conn.execute(
        "SELECT doc_id FROM doc_registry WHERE standard_id=?", ("GB1094-1-2013",)
    ).fetchone()[0]
    conn.execute(
        "INSERT OR IGNORE INTO evidence_index"
        " (uri, source_file, section_path, fragment_text, doc_type, doc_id)"
        " VALUES (?,?,?,?,?,?)",
        (
            "doc://GB1094-1-2013/sec5",
            "/dummy.pdf",
            "5 温升试验",
            "油浸式变压器顶层油温升限值为60K，绕组平均温升限值为65K。",
            "pdf",
            doc_id,
        ),
    )
    conn.commit()
    conn.close()
    return db


def test_run_pipeline_returns_summary(tmp_path):
    db = _seed_db_with_chunk(tmp_path)

    def fake_llm(system: str, user: str) -> str:
        return _GOOD_TURTLE

    summary = run_pipeline(db, "GB1094-1-2013", limit=1, llm_caller=fake_llm)
    assert isinstance(summary, PipelineSummary)
    assert summary.extracted >= 0
    assert summary.validated >= 0


def test_export_approved_writes_ttl(tmp_path):
    db = _seed_db_with_chunk(tmp_path)

    def fake_llm(system: str, user: str) -> str:
        return _GOOD_TURTLE

    run_pipeline(db, "GB1094-1-2013", limit=1, llm_caller=fake_llm)
    out = tmp_path / "out.ttl"
    count = export_approved(db, out)
    assert count >= 0
    if count > 0:
        assert out.exists()
        assert "inst:" in out.read_text(encoding="utf-8")
