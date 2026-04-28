"""TDD tests for confidence_scorer — RED phase."""
import sqlite3
from pathlib import Path

import pytest

from src.pipeline.confidence_scorer import (
    ConfidenceBreakdown,
    compute_confidence,
    score_all,
    score_result,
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


def _insert_human_review(db: Path, result_id: int, decision: str = "accept") -> None:
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "INSERT OR REPLACE INTO human_reviews (result_id, decision, reviewer_id)"
            " VALUES (?,?,?)",
            (result_id, decision, "test_reviewer"),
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

_TURTLE_STANDARD_PROV = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI ;
    bdt:confidence 0.9 ;
    bdt:provenance "standard" .
"""

_TURTLE_DATA_PROV = """\
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix inst: <urn:substation:instance:> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .

inst:h2_threshold a owl:NamedIndividual ;
    bdt:evidenceURI "doc://STD001/section-4.1"^^xsd:anyURI ;
    bdt:confidence 0.6 ;
    bdt:provenance "data" .
"""


def _seed_db(tmp_path: Path) -> Path:
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://STD001/section-4.1", _SAMPLE_TURTLE)
    return db


# ---------------------------------------------------------------------------
# compute_confidence — pure function tests
# ---------------------------------------------------------------------------

def test_compute_confidence_standard():
    assert compute_confidence("standard") == 1.0


def test_compute_confidence_expert():
    assert compute_confidence("expert") == 0.85


def test_compute_confidence_data():
    assert compute_confidence("data") == 0.7


def test_compute_confidence_llm_inferred():
    assert compute_confidence("llm_inferred") == 0.4


def test_compute_confidence_unknown_provenance_defaults_to_low():
    assert compute_confidence("unknown_source") == 0.4


def test_compute_confidence_expert_verified_boosts_data():
    # data + expert_verified → 0.7 + 0.15 = 0.85
    assert compute_confidence("data", expert_verified=True) == pytest.approx(0.85, abs=0.001)


def test_compute_confidence_expert_verified_boosts_llm_inferred():
    # llm_inferred + expert_verified → 0.4 + 0.15 = 0.55
    assert compute_confidence("llm_inferred", expert_verified=True) == pytest.approx(0.55, abs=0.001)


def test_compute_confidence_expert_verified_no_effect_on_standard():
    # standard 已最高，expert_verified 无加成
    assert compute_confidence("standard", expert_verified=True) == 1.0


def test_compute_confidence_expert_verified_no_effect_on_expert():
    # expert 类型不在加成范围内（仅 data/llm_inferred 有效）
    assert compute_confidence("expert", expert_verified=True) == 0.85


def test_compute_confidence_time_decay_ten_years():
    # data + 3650 天 → decay = max(0.5, 1 - 3650/3650) = max(0.5, 0.0) = 0.5
    # → 0.7 * 0.5 = 0.35
    result = compute_confidence("data", age_days=3650)
    assert result == pytest.approx(0.35, abs=0.001)


def test_compute_confidence_time_decay_exceeds_minimum():
    # data + 10000 天 → decay = max(0.5, 1 - 10000/3650) = 0.5 → 0.7 * 0.5 = 0.35
    result = compute_confidence("data", age_days=10000)
    assert result == pytest.approx(0.35, abs=0.001)


def test_compute_confidence_time_decay_only_applies_to_data():
    # llm_inferred 不受时间衰减影响
    assert compute_confidence("llm_inferred", age_days=3650) == pytest.approx(0.4, abs=0.001)


# ---------------------------------------------------------------------------
# score_result — DB integration
# ---------------------------------------------------------------------------

def test_score_result_no_provenance_defaults_llm_inferred(tmp_path):
    """Turtle 中无 bdt:provenance → 默认 llm_inferred → final=0.4"""
    db = _seed_db(tmp_path)
    conn = sqlite3.connect(db)
    try:
        rid = conn.execute(
            "SELECT result_id FROM extraction_results LIMIT 1"
        ).fetchone()[0]
    finally:
        conn.close()

    bd = score_result(db, rid)
    assert isinstance(bd, ConfidenceBreakdown)
    assert bd.provenance == "llm_inferred"
    assert bd.final_score == pytest.approx(0.4, abs=0.001)


def test_score_result_human_accept_boosts_llm_inferred(tmp_path):
    """人工 accept → expert_verified=True → llm_inferred 0.4 + 0.15 = 0.55"""
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://x/1", _SAMPLE_TURTLE)
    _insert_human_review(db, rid, decision="accept")

    bd = score_result(db, rid)
    assert bd.expert_verified is True
    assert bd.final_score == pytest.approx(0.55, abs=0.001)


def test_score_result_standard_provenance(tmp_path):
    """Turtle 含 bdt:provenance 'standard' → base_score=1.0，final=1.0"""
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://x/2", _TURTLE_STANDARD_PROV)

    bd = score_result(db, rid)
    assert bd.provenance == "standard"
    assert bd.base_score == pytest.approx(1.0, abs=0.001)
    assert bd.final_score == pytest.approx(1.0, abs=0.001)


def test_score_result_invalid_result_id_raises(tmp_path):
    db = _make_db(tmp_path)
    with pytest.raises(ValueError, match="99999"):
        score_result(db, 99999)


# ---------------------------------------------------------------------------
# score_all — batch
# ---------------------------------------------------------------------------

def test_score_all_empty_db(tmp_path):
    db = _make_db(tmp_path)
    assert score_all(db) == []


def test_score_all_returns_list(tmp_path):
    db = _make_db(tmp_path)
    rid1 = _insert_extraction(db, "doc://x/1", _SAMPLE_TURTLE)
    rid2 = _insert_extraction(db, "doc://x/2", _TURTLE_STANDARD_PROV)

    results = score_all(db)
    assert len(results) == 2
    assert all(isinstance(r, ConfidenceBreakdown) for r in results)


def test_score_all_skips_invalid_extractions(tmp_path):
    """is_valid=0 的条目不参与评分"""
    db = _make_db(tmp_path)
    _insert_extraction(db, "doc://x/1", _SAMPLE_TURTLE, is_valid=1)
    _insert_extraction(db, "doc://x/2", _SAMPLE_TURTLE, is_valid=0)

    results = score_all(db)
    assert len(results) == 1


def test_score_result_time_decay_via_db(tmp_path):
    """data provenance + 旧 extracted_at → final_score < base_score（时间衰减生效）"""
    db = _make_db(tmp_path)
    rid = _insert_extraction(db, "doc://x/1", _TURTLE_DATA_PROV)
    # 手动将 extracted_at 更新为 2020-01-01（约 5 年前）
    conn = sqlite3.connect(db)
    try:
        conn.execute(
            "UPDATE extraction_results SET extracted_at=? WHERE result_id=?",
            ("2020-01-01 00:00:00", rid),
        )
        conn.commit()
    finally:
        conn.close()

    bd = score_result(db, rid)
    assert bd.provenance == "data"
    assert bd.age_days > 0
    assert bd.final_score < bd.base_score
