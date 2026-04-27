"""TDD tests for kb_versioner — RED phase."""
import sqlite3
from pathlib import Path

import pytest

from src.pipeline.kb_versioner import (
    KbChangeSummary,
    KbVersion,
    create_version,
    diff_versions,
    list_versions,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _make_db(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    from src.pipeline.init_db import init_db
    init_db(db)
    return db


def _insert_extraction(db: Path, chunk_uri: str, turtle: str, is_valid: int = 1) -> int:
    conn = sqlite3.connect(db)
    try:
        cur = conn.execute(
            "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
            " VALUES (?,?,?,?,?,?)",
            (chunk_uri, "monitoring_qty", turtle, is_valid, 0.85, "valid"),
        )
        rid = cur.lastrowid
        conn.commit()
        return rid
    finally:
        conn.close()


def _insert_validation(db: Path, result_id: int, arb_decision: str = "accept") -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO validation_results"
            " (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
            " VALUES (?,?,?,?,?)",
            (result_id, 1, 1, 0, arb_decision),
        )
        conn.commit()
    finally:
        conn.close()


_SAMPLE_TURTLE = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""

_SAMPLE_TURTLE_2 = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI ;
    bdt:confidence 0.9 .

inst:c2h2_threshold a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.2"^^xsd:anyURI ;
    bdt:confidence 0.85 .
"""


def _seed_db(tmp_path: Path) -> Path:
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://STD001/section-4.1", _SAMPLE_TURTLE)
    _insert_validation(db, rid, arb_decision="accept")
    return db


# ---------------------------------------------------------------------------
# create_version
# ---------------------------------------------------------------------------

def test_create_version_writes_ttl(tmp_path):
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    result = create_version(db, ttl_dir, "kb-v1.0.0")
    assert (ttl_dir / "kb-v1.0.0.ttl").exists()


def test_create_version_records_in_db(tmp_path):
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    create_version(db, ttl_dir, "kb-v1.0.0")

    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT tag, triple_count FROM kb_versions WHERE tag=?", ("kb-v1.0.0",)
        ).fetchone()
    finally:
        conn.close()

    assert row is not None
    assert row[0] == "kb-v1.0.0"
    assert row[1] > 0


def test_create_version_returns_kb_version(tmp_path):
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    result = create_version(db, ttl_dir, "kb-v1.0.0")

    assert isinstance(result, KbVersion)
    assert result.tag == "kb-v1.0.0"
    assert result.triple_count > 0
    assert result.version_id >= 1
    assert result.created_at != ""


def test_create_version_duplicate_tag_raises(tmp_path):
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    create_version(db, ttl_dir, "kb-v1.0.0")
    with pytest.raises(ValueError, match="kb-v1.0.0"):
        create_version(db, ttl_dir, "kb-v1.0.0")


def test_create_version_duplicate_tag_preserves_snapshot(tmp_path):
    """重复 tag 时已有快照文件内容不被覆盖。"""
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    create_version(db, ttl_dir, "kb-v1.0.0")
    original_content = (ttl_dir / "kb-v1.0.0.ttl").read_text(encoding="utf-8")

    with pytest.raises(ValueError):
        create_version(db, ttl_dir, "kb-v1.0.0")

    assert (ttl_dir / "kb-v1.0.0.ttl").read_text(encoding="utf-8") == original_content


# ---------------------------------------------------------------------------
# diff_versions
# ---------------------------------------------------------------------------

def test_diff_versions_identical(tmp_path):
    ttl = tmp_path / "a.ttl"
    ttl.write_text(_SAMPLE_TURTLE, encoding="utf-8")
    summary = diff_versions(ttl, ttl)
    assert summary.added == 0
    assert summary.removed == 0
    assert summary.modified_subjects == []


def test_diff_versions_added_triples(tmp_path):
    ttl_a = tmp_path / "a.ttl"
    ttl_b = tmp_path / "b.ttl"
    ttl_a.write_text(_SAMPLE_TURTLE, encoding="utf-8")
    ttl_b.write_text(_SAMPLE_TURTLE_2, encoding="utf-8")

    summary = diff_versions(ttl_a, ttl_b)
    # _SAMPLE_TURTLE_2 has extra triples for inst:c2h2_threshold
    assert summary.added > 0
    assert summary.removed == 0


def test_diff_versions_removed_triples(tmp_path):
    ttl_a = tmp_path / "a.ttl"
    ttl_b = tmp_path / "b.ttl"
    ttl_a.write_text(_SAMPLE_TURTLE_2, encoding="utf-8")
    ttl_b.write_text(_SAMPLE_TURTLE, encoding="utf-8")

    summary = diff_versions(ttl_a, ttl_b)
    assert summary.removed > 0
    assert summary.added == 0


def test_diff_versions_modified_subjects(tmp_path):
    turtle_v1 = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ; bdt:confidence 0.8 .
"""
    turtle_v2 = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ; bdt:confidence 0.95 .
"""
    ttl_a = tmp_path / "v1.ttl"
    ttl_b = tmp_path / "v2.ttl"
    ttl_a.write_text(turtle_v1, encoding="utf-8")
    ttl_b.write_text(turtle_v2, encoding="utf-8")

    summary = diff_versions(ttl_a, ttl_b)
    # inst:x's confidence triple changed → inst:x appears in modified_subjects
    assert any("inst:x" in s or "x" in s for s in summary.modified_subjects)


# ---------------------------------------------------------------------------
# list_versions
# ---------------------------------------------------------------------------

def test_list_versions_empty(tmp_path):
    db = _make_db(tmp_path)
    versions = list_versions(db)
    assert versions == []


def test_list_versions_ordered(tmp_path):
    db = _seed_db(tmp_path)
    ttl_dir = tmp_path / "snapshots"
    create_version(db, ttl_dir, "kb-v1.0.0")
    create_version(db, ttl_dir, "kb-v1.1.0")

    versions = list_versions(db)
    assert len(versions) == 2
    assert versions[0].tag == "kb-v1.0.0"
    assert versions[1].tag == "kb-v1.1.0"
    assert versions[0].version_id < versions[1].version_id
