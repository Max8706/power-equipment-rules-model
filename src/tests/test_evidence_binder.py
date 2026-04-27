"""TDD tests for evidence_binder — RED phase."""
import sqlite3
import tempfile
from pathlib import Path

import pytest

from src.pipeline.evidence_binder import (
    EvidenceLink,
    TraceabilityReport,
    audit_traceability,
    export_approved_ttl,
    parse_evidence_uris,
    resolve_uri,
)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _make_db(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    from src.pipeline.init_db import init_db
    init_db(db)
    return db


def _insert_evidence(db: Path, uri: str, text: str, standard_id: str = "STD001") -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT OR IGNORE INTO doc_registry (standard_id, title, file_path, doc_type)"
            " VALUES (?, ?, ?, ?)",
            (standard_id, standard_id, f"/fake/{standard_id}.pdf", "pdf"),
        )
        doc_id = conn.execute(
            "SELECT doc_id FROM doc_registry WHERE standard_id=?", (standard_id,)
        ).fetchone()[0]
        conn.execute(
            "INSERT OR IGNORE INTO evidence_index (uri, source_file, section_path, fragment_text, doc_id)"
            " VALUES (?,?,?,?,?)",
            (uri, f"/fake/{standard_id}.pdf", "sec-1", text, doc_id),
        )
        conn.commit()
    finally:
        conn.close()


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


def _insert_validation(db: Path, result_id: int, arb_decision: str = "accept", needs_arb: int = 0) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO validation_results"
            " (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
            " VALUES (?,?,?,?,?)",
            (result_id, 1, 1, needs_arb, arb_decision),
        )
        conn.commit()
    finally:
        conn.close()


def _insert_human_review(db: Path, result_id: int, decision: str, turtle: str = None) -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO human_reviews (result_id, decision, turtle_text)"
            " VALUES (?,?,?)",
            (result_id, decision, turtle),
        )
        conn.commit()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# parse_evidence_uris
# ---------------------------------------------------------------------------

SAMPLE_TURTLE = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold_110kv a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI ;
    bdt:confidence 0.9 .

inst:h2_threshold_220kv a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.2"^^xsd:anyURI ;
    bdt:confidence 0.85 .
"""

def test_parse_evidence_uris_finds_two():
    uris = parse_evidence_uris(SAMPLE_TURTLE)
    assert set(uris) == {"doc://STD001/section-4.1", "doc://STD001/section-4.2"}


def test_parse_evidence_uris_empty_turtle():
    assert parse_evidence_uris("") == []


def test_parse_evidence_uris_no_evidence_uri():
    turtle = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ; bdt:confidence 0.8 .
"""
    assert parse_evidence_uris(turtle) == []


def test_parse_evidence_uris_deduplicates():
    turtle = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:a a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI .
inst:b a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI .
"""
    uris = parse_evidence_uris(turtle)
    assert uris.count("doc://STD001/section-4.1") == 1


# ---------------------------------------------------------------------------
# resolve_uri
# ---------------------------------------------------------------------------

def test_resolve_uri_found(tmp_path):
    db = _make_db(tmp_path)
    _insert_evidence(db, "doc://STD001/section-4.1", "H2 threshold text")
    result = resolve_uri(db, "doc://STD001/section-4.1")
    assert result is not None
    assert result["uri"] == "doc://STD001/section-4.1"
    assert "H2 threshold" in result["fragment_text"]


def test_resolve_uri_not_found(tmp_path):
    db = _make_db(tmp_path)
    result = resolve_uri(db, "doc://MISSING/section-1")
    assert result is None


def test_resolve_uri_chinese_section(tmp_path):
    db = _make_db(tmp_path)
    uri = "doc://GB1094-1-2013/4.1 额定容量"
    _insert_evidence(db, uri, "额定容量相关内容", "GB1094-1-2013")
    result = resolve_uri(db, uri)
    assert result is not None
    assert result["uri"] == uri


# ---------------------------------------------------------------------------
# audit_traceability
# ---------------------------------------------------------------------------

def test_audit_traceability_all_resolved(tmp_path):
    db = _make_db(tmp_path)
    uri = "doc://STD001/section-4.1"
    _insert_evidence(db, uri, "some text")

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ;
    bdt:evidenceURI "{uri}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, uri, turtle)
    _insert_validation(db, rid, arb_decision="accept")

    report = audit_traceability(db)
    assert report.total_approved == 1
    assert report.resolved == 1
    assert report.unresolved == 0
    assert report.traceability_rate == 1.0


def test_audit_traceability_unresolved(tmp_path):
    db = _make_db(tmp_path)
    # evidence URI NOT inserted into evidence_index
    turtle = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:y a owl:NamedIndividual ;
    bdt:evidenceURI "doc://GHOST/section-1"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, "doc://STD001/chunk-1", turtle)
    _insert_validation(db, rid, arb_decision="accept")

    report = audit_traceability(db)
    assert report.unresolved == 1
    assert report.traceability_rate < 1.0


def test_audit_traceability_human_accept_wins(tmp_path):
    """Human accept overrides arb_decision — both accepted, 1 approved total."""
    db = _make_db(tmp_path)
    uri = "doc://STD001/section-1"
    _insert_evidence(db, uri, "text")

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:z a owl:NamedIndividual ;
    bdt:evidenceURI "{uri}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, uri, turtle)
    _insert_validation(db, rid, arb_decision="accept", needs_arb=1)
    _insert_human_review(db, rid, decision="accept")

    report = audit_traceability(db)
    assert report.total_approved == 1


def test_audit_traceability_human_reject_excluded(tmp_path):
    """Human reject → excluded from approved set."""
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://STD001/c1", "# irrelevant")
    _insert_validation(db, rid, arb_decision="accept")
    _insert_human_review(db, rid, decision="reject")

    report = audit_traceability(db)
    assert report.total_approved == 0


def test_audit_traceability_empty_db(tmp_path):
    db = _make_db(tmp_path)
    report = audit_traceability(db)
    assert report.total_approved == 0
    assert report.total_links == 0
    assert report.traceability_rate == 1.0  # vacuous truth


def test_audit_traceability_multi_uri_per_row(tmp_path):
    """一行 Turtle 含两个 URI：total_approved=1 但 total_links=2。"""
    db = _make_db(tmp_path)
    uri1 = "doc://STD001/section-4.1"
    uri2 = "doc://STD001/section-4.2"
    _insert_evidence(db, uri1, "text1")
    # uri2 故意不插入，测试 unresolved 计数

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:a a owl:NamedIndividual ;
    bdt:evidenceURI "{uri1}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
inst:b a owl:NamedIndividual ;
    bdt:evidenceURI "{uri2}"^^xsd:anyURI ;
    bdt:confidence 0.8 .
"""
    rid = _insert_extraction(db, uri1, turtle)
    _insert_validation(db, rid, arb_decision="accept")

    report = audit_traceability(db)
    assert report.total_approved == 1
    assert report.total_links == 2
    assert report.resolved == 1
    assert report.unresolved == 1
    assert report.traceability_rate == 0.5


def test_audit_traceability_links_detail(tmp_path):
    db = _make_db(tmp_path)
    uri = "doc://STD001/section-4.1"
    _insert_evidence(db, uri, "text")

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ;
    bdt:evidenceURI "{uri}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, uri, turtle)
    _insert_validation(db, rid, arb_decision="accept")

    report = audit_traceability(db)
    assert len(report.links) == 1
    link = report.links[0]
    assert isinstance(link, EvidenceLink)
    assert link.evidence_uri == uri
    assert link.resolved is True


# ---------------------------------------------------------------------------
# export_approved_ttl
# ---------------------------------------------------------------------------

def test_export_approved_ttl_empty(tmp_path):
    db = _make_db(tmp_path)
    out = tmp_path / "approved.ttl"
    count = export_approved_ttl(db, out)
    assert count == 0
    assert out.exists()


def test_export_approved_ttl_writes_accepted(tmp_path):
    db = _make_db(tmp_path)
    uri = "doc://STD001/section-4.1"
    _insert_evidence(db, uri, "text")

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ;
    bdt:evidenceURI "{uri}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, uri, turtle)
    _insert_validation(db, rid, arb_decision="accept")

    out = tmp_path / "approved.ttl"
    count = export_approved_ttl(db, out)
    assert count == 1
    content = out.read_text(encoding="utf-8")
    assert "inst:x" in content
    assert "bdt:evidenceURI" in content


def test_export_approved_ttl_human_repair_uses_repaired_turtle(tmp_path):
    """Human repair turtle overrides original extraction turtle."""
    db = _make_db(tmp_path)
    orig_turtle = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:original a owl:NamedIndividual ; bdt:confidence 0.5 .
"""
    repaired_turtle = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:repaired a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-1"^^xsd:anyURI ;
    bdt:confidence 0.95 .
"""
    rid = _insert_extraction(db, "doc://STD001/c1", orig_turtle)
    _insert_validation(db, rid, arb_decision="pending", needs_arb=1)
    _insert_human_review(db, rid, decision="repair", turtle=repaired_turtle)

    out = tmp_path / "approved.ttl"
    count = export_approved_ttl(db, out)
    assert count == 1
    content = out.read_text(encoding="utf-8")
    assert "inst:repaired" in content
    assert "inst:original" not in content


def test_export_approved_ttl_rejects_excluded(tmp_path):
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://STD001/c1", "# no triples")
    _insert_validation(db, rid, arb_decision="reject")

    out = tmp_path / "approved.ttl"
    count = export_approved_ttl(db, out)
    assert count == 0


def test_export_approved_ttl_is_valid_rdflib(tmp_path):
    """Exported TTL must parse cleanly with rdflib."""
    db = _make_db(tmp_path)
    uri = "doc://STD001/section-4.1"
    _insert_evidence(db, uri, "text")

    turtle = f"""\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
inst:x a owl:NamedIndividual ;
    bdt:evidenceURI "{uri}"^^xsd:anyURI ;
    bdt:confidence 0.9 .
"""
    rid = _insert_extraction(db, uri, turtle)
    _insert_validation(db, rid, arb_decision="accept")

    out = tmp_path / "approved.ttl"
    export_approved_ttl(db, out)

    from rdflib import Graph
    g = Graph()
    g.parse(str(out), format="turtle")
    assert len(g) > 0
