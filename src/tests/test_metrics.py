"""TDD 测试：批量运行指标模块（test_metrics.py）。"""
import csv
import sqlite3
from pathlib import Path

import pytest

from src.pipeline.init_db import init_db


_TURTLE_VALID = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold a owl:NamedIndividual, :DGA_H2 ;
    :thresholdAttentionValue 150.0 ;
    bdt:evidenceURI "doc://std/sec1"^^xsd:anyURI ;
    bdt:confidence 0.82 .\
"""


def _seed_db(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO evidence_index (uri, source_file, fragment_text, doc_type)"
        " VALUES (?,?,?,?)",
        ("doc://STD1/sec1", "/d.pdf", "油浸式变压器顶层油温升", "pdf"),
    )
    conn.execute(
        "INSERT INTO evidence_index (uri, source_file, fragment_text, doc_type)"
        " VALUES (?,?,?,?)",
        ("doc://STD1/sec2", "/d.pdf", "绝缘电阻测量", "pdf"),
    )
    # extraction_results: 1 valid (high conf), 1 invalid
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://STD1/sec1", "monitoring_qty", _TURTLE_VALID, 1, 0.82, "valid"),
    )
    r1 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://STD1/sec2", "monitoring_qty", "INVALID", 0, 0.0, "invalid"),
    )
    r2 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    # validation_results
    conn.execute(
        "INSERT INTO validation_results (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
        " VALUES (?,?,?,?,?)",
        (r1, 1, 1, 0, "accept"),
    )
    conn.execute(
        "INSERT INTO validation_results (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
        " VALUES (?,?,?,?,?)",
        (r2, 0, 0, 1, "reject"),
    )
    conn.commit()
    conn.close()
    return db


# ---------------------------------------------------------------------------
# collect_stage_metrics
# ---------------------------------------------------------------------------


def test_collect_stage_metrics_empty(tmp_path):
    db = tmp_path / "e.db"
    init_db(db)
    from src.pipeline.metrics import collect_stage_metrics
    m = collect_stage_metrics(db)
    assert m.extracted_total == 0
    assert m.extracted_valid == 0
    assert m.avg_confidence == 0.0


def test_collect_stage_metrics_with_data(tmp_path):
    db = _seed_db(tmp_path)
    from src.pipeline.metrics import collect_stage_metrics
    m = collect_stage_metrics(db)
    assert m.extracted_total == 2
    assert m.extracted_valid == 1
    assert m.extracted_invalid == 1
    assert m.avg_confidence > 0
    assert ">=0.7" in m.confidence_buckets
    assert m.confidence_buckets[">=0.7"] == 1


# ---------------------------------------------------------------------------
# collect_gate_metrics
# ---------------------------------------------------------------------------


def test_collect_gate_metrics(tmp_path):
    db = _seed_db(tmp_path)
    from src.pipeline.metrics import collect_gate_metrics
    g = collect_gate_metrics(db)
    assert g.needs_arb_count == 1
    assert g.arb_reject == 1
    assert g.arb_accept == 0
    assert 0.0 <= g.pass_rate <= 1.0


# ---------------------------------------------------------------------------
# collect_kb_metrics
# ---------------------------------------------------------------------------


def test_collect_kb_metrics_no_ttl(tmp_path):
    from src.pipeline.metrics import KbMetrics, collect_kb_metrics
    ttl_path = tmp_path / "nonexistent.ttl"
    m = collect_kb_metrics(ttl_path, tmp_path)
    assert isinstance(m, KbMetrics)
    assert m.triples_total == 0
    assert m.individuals_total == 0
    assert m.evidence_uri_rate == 0.0


def test_collect_kb_metrics_with_ttl(tmp_path):
    ttl_path = tmp_path / "out.ttl"
    ttl_path.write_text(_TURTLE_VALID, encoding="utf-8")
    from src.pipeline.metrics import collect_kb_metrics
    m = collect_kb_metrics(ttl_path, tmp_path)
    assert m.triples_total > 0
    assert m.individuals_total >= 1
    assert m.evidence_uri_rate == 1.0


# ---------------------------------------------------------------------------
# render_report
# ---------------------------------------------------------------------------


def test_render_report_contains_sections(tmp_path):
    db = _seed_db(tmp_path)
    from src.pipeline.metrics import (
        GateMetrics,
        KbMetrics,
        StageMetrics,
        collect_gate_metrics,
        collect_stage_metrics,
        render_report,
    )
    stage = collect_stage_metrics(db)
    gate = collect_gate_metrics(db)
    kb = KbMetrics(
        triples_total=50,
        individuals_total=20,
        relations_total=30,
        evidence_uri_rate=1.0,
        schema_class_count=15,
    )
    report = render_report(stage, gate, kb)
    assert "## 抽取阶段" in report
    assert "## 仲裁闸门" in report
    assert "## 知识库" in report
    assert "## 验收目标对照" in report


def test_render_report_marks_not_achieved(tmp_path):
    db = _seed_db(tmp_path)
    from src.pipeline.metrics import (
        GateMetrics,
        KbMetrics,
        StageMetrics,
        collect_gate_metrics,
        collect_stage_metrics,
        render_report,
    )
    stage = collect_stage_metrics(db)
    gate = collect_gate_metrics(db)
    kb = KbMetrics(
        triples_total=10,
        individuals_total=5,
        relations_total=5,
        evidence_uri_rate=0.8,
        schema_class_count=5,
    )
    report = render_report(stage, gate, kb)
    assert "未达成" in report


# ---------------------------------------------------------------------------
# export_sample_for_review
# ---------------------------------------------------------------------------


def test_export_sample_for_review(tmp_path):
    db = _seed_db(tmp_path)
    out_csv = tmp_path / "sample.csv"
    from src.pipeline.metrics import export_sample_for_review
    count = export_sample_for_review(db, 10, out_csv)
    assert count >= 1
    assert out_csv.exists()
    rows = list(csv.DictReader(out_csv.open(encoding="utf-8")))
    assert len(rows) == count
    assert "result_id" in rows[0]
    assert "turtle_text" in rows[0]
    assert "expert_decision" in rows[0]
