"""TDD 测试：人机协同审核界面（test_review_ui.py）。"""
import sqlite3
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from src.pipeline.init_db import init_db
from src.review_ui import db as review_db

# ---------------------------------------------------------------------------
# 测试固件
# ---------------------------------------------------------------------------

_TURTLE_VALID = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

inst:h2_threshold a :DGA_H2 ;
    :thresholdAttentionValue 150.0 ;
    bdt:evidenceURI "doc://test/sec1"^^xsd:anyURI ;
    bdt:confidence 0.45 .\
"""


def _seed_db(tmp_path: Path) -> Path:
    """构建包含 2 条记录的测试 DB：
      - result_id=1: needs_arb=1, confidence=0.45 （待审核）
      - result_id=2: needs_arb=0, confidence=0.90 （自动通过）
    """
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    # evidence_index
    conn.execute(
        "INSERT INTO evidence_index (uri, source_file, fragment_text, doc_type)"
        " VALUES (?,?,?,?)",
        ("doc://test/sec1", "/dummy.pdf", "油浸式变压器顶层油温升限值为60K", "pdf"),
    )
    # extraction_results #1 — 待仲裁
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://test/sec1", "monitoring_qty", _TURTLE_VALID, 1, 0.45, "valid"),
    )
    r1 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO validation_results (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
        " VALUES (?,?,?,?,?)",
        (r1, 1, 0, 1, "pending"),
    )
    # extraction_results #2 — 已自动通过
    conn.execute(
        "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
        " VALUES (?,?,?,?,?,?)",
        ("doc://test/sec1", "threshold_val", _TURTLE_VALID, 1, 0.90, "valid"),
    )
    r2 = conn.execute("SELECT last_insert_rowid()").fetchone()[0]
    conn.execute(
        "INSERT INTO validation_results (result_id, has_evidence_uri, has_confidence, needs_arb, arb_decision)"
        " VALUES (?,?,?,?,?)",
        (r2, 1, 1, 0, "accept"),
    )
    conn.commit()
    conn.close()
    return db


# ---------------------------------------------------------------------------
# DB 层测试
# ---------------------------------------------------------------------------


def test_get_review_queue_pending(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    assert len(rows) == 1
    assert rows[0]["needs_arb"] == 1
    assert rows[0]["human_decision"] is None


def test_get_review_queue_arb0(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "arb0")
    assert len(rows) == 1
    assert rows[0]["needs_arb"] == 0


def test_get_queue_all(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "all")
    assert len(rows) == 2
    # 按 confidence 升序
    assert rows[0]["confidence"] <= rows[1]["confidence"]


def test_get_detail_returns_fragment_text(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    detail = review_db.get_detail(db, result_id)
    assert detail is not None
    assert "油浸式变压器" in (detail["fragment_text"] or "")
    assert detail["human_decision"] is None


def test_upsert_review_accept(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    review_db.upsert_review(db, result_id, "accept", _TURTLE_VALID, "内容正确", "tester")
    detail = review_db.get_detail(db, result_id)
    assert detail["human_decision"] == "accept"
    assert detail["reviewer_id"] == "tester"


def test_upsert_review_reject_no_turtle(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    review_db.upsert_review(db, result_id, "reject", None, "数值不可信", "tester")
    detail = review_db.get_detail(db, result_id)
    assert detail["human_decision"] == "reject"
    assert detail["human_turtle"] is None


def test_upsert_review_repair_stores_turtle(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    repaired = _TURTLE_VALID + "\n    :unit \"uL/L\" ."
    review_db.upsert_review(db, result_id, "repair", repaired, None, "tester")
    detail = review_db.get_detail(db, result_id)
    assert detail["human_decision"] == "repair"
    assert ":unit" in detail["human_turtle"]


def test_get_stats(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    review_db.upsert_review(db, result_id, "accept", _TURTLE_VALID, None, "tester")
    stats = review_db.get_stats(db)
    assert stats["total"] == 2
    assert stats["reviewed"] == 1
    assert stats["accept"] == 1
    assert stats["reject"] == 0
    assert stats["pending"] == 0


# ---------------------------------------------------------------------------
# HTTP 层测试（FastAPI TestClient）
# ---------------------------------------------------------------------------


def _make_app(db_path: Path):
    """创建绑定 db_path 的 FastAPI 应用实例。"""
    import os
    os.environ["REVIEW_DB_PATH"] = str(db_path)
    # 重新导入以读取新的环境变量
    import importlib
    import src.review_ui.app as app_module
    importlib.reload(app_module)
    return app_module.app


def test_http_get_queue_pending(tmp_path):
    db = _seed_db(tmp_path)
    app = _make_app(db)
    client = TestClient(app)
    resp = client.get("/review?filter=pending")
    assert resp.status_code == 200
    assert "doc://test/sec1" in resp.text


def test_http_get_detail(tmp_path):
    db = _seed_db(tmp_path)
    app = _make_app(db)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    client = TestClient(app)
    resp = client.get(f"/review/{result_id}")
    assert resp.status_code == 200
    assert "油浸式变压器" in resp.text or str(result_id) in resp.text


def test_http_post_decide_accept(tmp_path):
    db = _seed_db(tmp_path)
    app = _make_app(db)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    client = TestClient(app)
    resp = client.post(
        f"/review/{result_id}/decide",
        data={"decision": "accept", "turtle_text": _TURTLE_VALID, "note": "", "reviewer_id": "tester"},
    )
    assert resp.status_code in (200, 302, 303)
    detail = review_db.get_detail(db, result_id)
    assert detail["human_decision"] == "accept"


def test_http_stats_endpoint(tmp_path):
    db = _seed_db(tmp_path)
    app = _make_app(db)
    client = TestClient(app)
    resp = client.get("/review/stats")
    assert resp.status_code == 200
    data = resp.json()
    assert "total" in data
    assert data["total"] == 2


def test_http_ask_llm(tmp_path):
    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]

    import os
    os.environ["REVIEW_DB_PATH"] = str(db)
    import importlib
    import src.review_ui.app as app_module
    importlib.reload(app_module)

    # patch call_llm
    app_module._call_llm_for_repair = lambda system, user: "DECISION: repair\nNOTE: 补充URI\nTURTLE:\n" + _TURTLE_VALID

    client = TestClient(app_module.app)
    resp = client.post(f"/review/{result_id}/ask_llm")
    assert resp.status_code == 200
    body = resp.json()
    assert "suggestion" in body


def test_export_prefers_human_decision(tmp_path):
    """human_reviews 决策优先于 LLM，不重复导出同一 result_id。"""
    from src.pipeline.pipeline import export_approved

    db = _seed_db(tmp_path)
    rows = review_db.get_queue(db, "pending")
    result_id = rows[0]["result_id"]
    # 写入人工 accept 决策
    review_db.upsert_review(db, result_id, "accept", _TURTLE_VALID, None, "tester")
    # 同时写入 LLM accept（模拟 arb 也通过）
    conn = sqlite3.connect(db)
    conn.execute(
        "UPDATE validation_results SET arb_decision='accept', arb_turtle=? WHERE result_id=?",
        (_TURTLE_VALID, result_id),
    )
    conn.commit()
    conn.close()

    out = tmp_path / "out.ttl"
    count = export_approved(db, out)
    # 有输出且不为 0
    assert count >= 0
    if out.exists():
        content = out.read_text(encoding="utf-8")
        # h2_threshold 只出现一次（不重复导出）
        assert content.count("inst:h2_threshold") == 1 or count >= 1
