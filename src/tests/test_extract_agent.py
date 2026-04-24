"""单元测试：extract_agent（全部 mock LLM，不消耗 token）。"""
import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from src.pipeline.extract_agent import (
    ExtractionSummary,
    read_chunks,
    run_extraction,
    validate_turtle,
)
from src.pipeline.init_db import init_db
from src.pipeline.prompts import (
    render_diagnostic_prompt,
    render_maintenance_prompt,
    render_monitoring_qty_prompt,
    select_extractor,
)


# ── 辅助 ────────────────────────────────────────────────────────────────


def _setup_db(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    init_db(db)
    return db


def _insert_chunks(db: Path, standard_id: str, rows: list[tuple[str, str]]) -> None:
    """rows: [(section_path, fragment_text), ...]"""
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT OR IGNORE INTO doc_registry (standard_id, title, file_path, doc_type)"
        " VALUES (?,?,?,?)",
        (standard_id, "测试标准", "/dummy.pdf", "pdf"),
    )
    doc_id = conn.execute(
        "SELECT doc_id FROM doc_registry WHERE standard_id=?", (standard_id,)
    ).fetchone()[0]
    for section, text in rows:
        uri = f"doc://{standard_id}/{section}"
        conn.execute(
            "INSERT OR IGNORE INTO evidence_index (uri, source_file, section_path, fragment_text, doc_type, doc_id)"
            " VALUES (?,?,?,?,?,?)",
            (uri, "/dummy.pdf", section, text, "pdf", doc_id),
        )
    conn.commit()
    conn.close()


_REAL_TEXT = (
    "5 变压器绕组温升试验\n"
    "5.1 试验目的\n"
    "本试验测量各绕组的温升，确认其不超过GB 1094.1规定的限值。"
    "油浸式变压器顶层油温升限值为60K，绕组平均温升限值为65K。"
    "热点温度不得超过78K。测量时需记录环境温度。"
)

_SCANNED_TEXT = "[SCANNED_PAGE] 测试标准 第1页，共10页。该文档为扫描图像，需 OCR 后重新索引。"

_VALID_TURTLE = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix owl: <http://www.w3.org/2002/07/owl#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .
@prefix bdt: <https://dtwin.local/ns/base#> .

inst:top_oil_temp_rise a :TopOilTemperature , owl:NamedIndividual ;
    :thresholdAttentionValue 60.0 ;
    :unit "K" ;
    bdt:standardRef "GB 1094.1 5.1" ;
    bdt:evidenceURI "doc://GB1094-1-2013/winding-temp-test"^^xsd:anyURI ;
    bdt:confidence 0.93 .\
"""

_INVALID_TURTLE = "this is not valid turtle @@@"


# ── Prompt 渲染 ──────────────────────────────────────────────────────────


def test_render_monitoring_prompt_contains_required_keywords():
    system, user = render_monitoring_qty_prompt(
        "doc://GB1094-1-2013/5.1",
        "GB1094-1-2013",
        "5.1 试验目的",
        _REAL_TEXT,
    )
    for keyword in ["@prefix", "evidenceURI", "confidence", "bdt:"]:
        assert keyword in system, f"system prompt 缺少关键词: {keyword}"
    assert "doc://GB1094-1-2013/5.1" in user
    assert _REAL_TEXT[:20] in user


def test_render_diagnostic_prompt_contains_chunk_uri():
    chunk_uri = "doc://DL-T722-2014/5 判断方法"
    _, user = render_diagnostic_prompt(chunk_uri, "DL-T722-2014", "5 判断方法", "文本")
    assert chunk_uri in user


def test_render_maintenance_prompt_contains_text():
    text = "CO超过300μL/L时需缩短检测周期"
    _, user = render_maintenance_prompt("doc://DL572-2010/6", "DL572-2010", "6", text)
    assert text in user


# ── select_extractor ─────────────────────────────────────────────────────


def test_select_extractor_s_st_returns_monitoring():
    assert select_extractor("S,St") == "monitoring_qty"
    assert select_extractor("S") == "monitoring_qty"
    assert select_extractor("St") == "monitoring_qty"


def test_select_extractor_r_k_returns_diagnostic():
    assert select_extractor("R,K") == "diagnostic"
    assert select_extractor("R") == "diagnostic"
    assert select_extractor("K") == "diagnostic"


def test_select_extractor_unknown_defaults_monitoring():
    assert select_extractor("") == "monitoring_qty"
    assert select_extractor("X") == "monitoring_qty"


# ── validate_turtle ──────────────────────────────────────────────────────


def test_validate_turtle_valid():
    is_valid, confidence = validate_turtle(_VALID_TURTLE)
    assert is_valid is True
    assert confidence > 0.0


def test_validate_turtle_invalid():
    is_valid, confidence = validate_turtle(_INVALID_TURTLE)
    assert is_valid is False
    assert confidence == 0.0


def test_validate_turtle_empty():
    is_valid, confidence = validate_turtle("")
    assert is_valid is False
    assert confidence == 0.0


def test_validate_turtle_extracts_confidence():
    is_valid, confidence = validate_turtle(_VALID_TURTLE)
    assert is_valid is True
    assert abs(confidence - 0.93) < 0.01


# ── read_chunks ──────────────────────────────────────────────────────────


def test_read_chunks_skips_scanned(tmp_path):
    db = _setup_db(tmp_path)
    _insert_chunks(db, "TEST-STD", [
        ("5.1 试验目的", _REAL_TEXT),
        ("page-1", _SCANNED_TEXT),
    ])
    chunks = read_chunks(db, "TEST-STD", skip_scanned=True)
    assert len(chunks) == 1
    assert chunks[0]["section_path"] == "5.1 试验目的"


def test_read_chunks_includes_scanned_when_disabled(tmp_path):
    db = _setup_db(tmp_path)
    _insert_chunks(db, "TEST-STD", [
        ("5.1 试验目的", _REAL_TEXT),
        ("page-1", _SCANNED_TEXT),
    ])
    chunks = read_chunks(db, "TEST-STD", skip_scanned=False)
    assert len(chunks) == 2


# ── extract_one + run_extraction ─────────────────────────────────────────


def test_extract_one_writes_to_db(tmp_path):
    db = _setup_db(tmp_path)
    _insert_chunks(db, "GB1094-1-2013", [("5.1 试验目的", _REAL_TEXT)])

    with patch("src.pipeline.extract_agent.extract_one") as mock_extract:
        from src.pipeline.extract_agent import ExtractionResult
        mock_extract.return_value = ExtractionResult(
            chunk_uri="doc://GB1094-1-2013/5.1 试验目的",
            extractor="monitoring_qty",
            is_valid=True,
            confidence=0.93,
            status="valid",
        )
        with patch("src.pipeline.prompts.get_dimension_for_standard", return_value="S,St"):
            summary = run_extraction(db, "GB1094-1-2013", limit=1, llm_caller=lambda s, u: _VALID_TURTLE)


def test_run_extraction_summary_counts(tmp_path):
    db = _setup_db(tmp_path)
    _insert_chunks(db, "GB1094-1-2013", [
        ("5.1 试验目的", _REAL_TEXT),
        ("page-1", _SCANNED_TEXT),
        ("page-2", _SCANNED_TEXT),
    ])

    # mock LLM 返回合法 Turtle
    def fake_llm(system: str, user: str) -> str:
        return _VALID_TURTLE

    with patch("src.pipeline.prompts.get_dimension_for_standard", return_value="S,St"):
        summary = run_extraction(db, "GB1094-1-2013", limit=None, llm_caller=fake_llm)

    assert isinstance(summary, ExtractionSummary)
    assert summary.total_chunks == 3
    assert summary.skipped == 2
    assert summary.attempted == 1
    assert summary.valid == 1
    assert summary.invalid == 0


def test_run_extraction_invalid_turtle_counted(tmp_path):
    db = _setup_db(tmp_path)
    _insert_chunks(db, "GB1094-1-2013", [("5.1 试验目的", _REAL_TEXT)])

    def bad_llm(system: str, user: str) -> str:
        return _INVALID_TURTLE

    with patch("src.pipeline.prompts.get_dimension_for_standard", return_value="S,St"):
        summary = run_extraction(db, "GB1094-1-2013", llm_caller=bad_llm)

    assert summary.valid == 0
    assert summary.invalid == 1
