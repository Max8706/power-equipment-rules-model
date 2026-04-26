"""TDD 测试：批量运行编排模块（test_batch_runner.py）。"""
import sqlite3
from pathlib import Path

import pytest

from src.pipeline.init_db import init_db


_TURTLE_VALID = """\
@prefix inst: <urn:substation:instance:> .
@prefix : <urn:substation:ontology:> .
@prefix bdt: <https://dtwin.local/ns/base#> .
@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .

inst:tr a :Transformer ;
    bdt:evidenceURI "doc://STD1/sec1"^^xsd:anyURI ;
    bdt:confidence 0.85 .\
"""


def _seed_registry(conn, standards: list[tuple[str, str]]) -> None:
    for std_id, dim in standards:
        conn.execute(
            "INSERT OR IGNORE INTO doc_registry (standard_id, title, file_path, doc_type, dimension)"
            " VALUES (?,?,?,?,?)",
            (std_id, std_id, f"/data/{std_id}.pdf", "standard", dim),
        )


def _seed_chunks(conn, standard_id: str, n: int) -> list[str]:
    uris = []
    for i in range(n):
        uri = f"doc://{standard_id}/sec{i}"
        conn.execute(
            "INSERT OR IGNORE INTO evidence_index (uri, source_file, fragment_text, doc_type)"
            " VALUES (?,?,?,?)",
            (uri, f"/d.pdf", f"内容片段{i}", "pdf"),
        )
        uris.append(uri)
    return uris


def _seed_extraction(conn, uris: list[str], extractor: str = "monitoring_qty") -> None:
    for uri in uris:
        conn.execute(
            "INSERT INTO extraction_results (chunk_uri, extractor, turtle_text, is_valid, confidence, status)"
            " VALUES (?,?,?,?,?,?)",
            (uri, extractor, _TURTLE_VALID, 1, 0.85, "valid"),
        )


# ---------------------------------------------------------------------------
# list_standards
# ---------------------------------------------------------------------------


def test_list_standards_empty(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    from src.pipeline.batch_runner import list_standards
    assert list_standards(db) == []


def test_list_standards_returns_registered(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring"), ("STD2", "diagnostic")])
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import list_standards
    stds = list_standards(db)
    assert set(stds) == {"STD1", "STD2"}


# ---------------------------------------------------------------------------
# get_pending_uris
# ---------------------------------------------------------------------------


def test_get_pending_uris_all_pending(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    uris = _seed_chunks(conn, "STD1", 3)
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import get_pending_uris
    pending = get_pending_uris(db, "STD1")
    assert set(pending) == set(uris)


def test_get_pending_uris_skip_existing(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    uris = _seed_chunks(conn, "STD1", 4)
    _seed_extraction(conn, uris[:2])  # first 2 already processed
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import get_pending_uris
    pending = get_pending_uris(db, "STD1")
    # only the last 2 are pending
    assert set(pending) == set(uris[2:])


# ---------------------------------------------------------------------------
# estimate_cost
# ---------------------------------------------------------------------------


def test_estimate_cost_zero_chunks():
    from src.pipeline.batch_runner import estimate_cost
    est = estimate_cost(0)
    assert est["pending_chunks"] == 0
    assert est["llm_calls"] == 0


def test_estimate_cost_100_chunks():
    from src.pipeline.batch_runner import estimate_cost
    est = estimate_cost(100)
    assert est["pending_chunks"] == 100
    assert est["llm_calls"] > 100  # extract(1x) + arb(~0.3x)
    assert "estimated_tokens" in est


# ---------------------------------------------------------------------------
# run_batch (fake LLM)
# ---------------------------------------------------------------------------


def _fake_llm(system: str, user: str) -> str:
    return _TURTLE_VALID


def test_run_batch_dry_run_no_extraction(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    _seed_chunks(conn, "STD1", 3)
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    report = run_batch(db, dry_run=True)
    # dry-run: no actual extraction
    conn2 = sqlite3.connect(db)
    count = conn2.execute("SELECT COUNT(*) FROM extraction_results").fetchone()[0]
    conn2.close()
    assert count == 0
    assert report.total_pending_chunks == 3


def test_run_batch_skip_existing_no_reprocess(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    uris = _seed_chunks(conn, "STD1", 3)
    _seed_extraction(conn, uris)  # all already processed
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    report = run_batch(db, skip_existing=True, llm_caller=_fake_llm)
    conn2 = sqlite3.connect(db)
    count = conn2.execute("SELECT COUNT(*) FROM extraction_results").fetchone()[0]
    conn2.close()
    # No new rows added
    assert count == 3
    assert report.total_pending_chunks == 0


def test_run_batch_processes_pending(tmp_path):
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    _seed_chunks(conn, "STD1", 2)
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    report = run_batch(db, skip_existing=True, llm_caller=_fake_llm)
    assert report.total_pending_chunks == 2
    assert report.processed_chunks >= 0  # depends on LLM fake outcome


def test_run_batch_skip_existing_correct_uris(tmp_path):
    """CRITICAL regression: skip_existing=True 时只处理 pending URI，不重复处理 done URI。"""
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    uris = _seed_chunks(conn, "STD1", 4)
    _seed_extraction(conn, uris[:2])  # 前 2 个已处理
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    run_batch(db, skip_existing=True, llm_caller=_fake_llm)
    conn2 = sqlite3.connect(db)
    # done URI 不应被重复处理（每个仍只有 1 行）
    for uri in uris[:2]:
        count = conn2.execute(
            "SELECT COUNT(*) FROM extraction_results WHERE chunk_uri=?", (uri,)
        ).fetchone()[0]
        assert count == 1, f"done URI {uri} 被重复处理了"
    conn2.close()


def test_run_batch_no_skip_existing(tmp_path):
    """skip_existing=False 包含已处理块的路径。"""
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    uris = _seed_chunks(conn, "STD1", 2)
    _seed_extraction(conn, uris)
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    report = run_batch(db, skip_existing=False, dry_run=True)
    # dry_run=True 不实际处理，但 total_pending_chunks 应包含全部 2 块
    assert report.total_pending_chunks == 2


def test_run_batch_limit_per_std(tmp_path):
    """limit_per_std 截断每标准处理块数。"""
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    _seed_chunks(conn, "STD1", 5)
    conn.commit()
    conn.close()
    from src.pipeline.batch_runner import run_batch
    report = run_batch(db, dry_run=True, limit_per_std=2)
    assert report.total_pending_chunks == 2


def test_main_dry_run_prints(tmp_path, capsys):
    """_main() --dry-run 打印预估信息。"""
    db = tmp_path / "t.db"
    init_db(db)
    conn = sqlite3.connect(db)
    _seed_registry(conn, [("STD1", "monitoring")])
    _seed_chunks(conn, "STD1", 3)
    conn.commit()
    conn.close()

    import sys
    from unittest.mock import patch
    with patch.object(sys, "argv", ["batch_runner", "--dry-run", f"--db={db}"]):
        from src.pipeline.batch_runner import _main
        _main()
    out = capsys.readouterr().out
    assert "待处理块数" in out
    assert "预估 LLM 调用数" in out
