"""单元测试：corpus_builder（全部使用 in-memory SQLite，不依赖真实 PDF）。"""
import sqlite3
import sys
import types
from pathlib import Path

import pytest

import src.pipeline.corpus_builder as cb
from src.pipeline.corpus_builder import (
    ChunkRecord,
    DocRecord,
    _make_uri,
    _is_text_unusable,
    _split_into_sections,
    _split_markdown_into_sections,
    build_corpus,
    extract_via_markitdown,
    index_doc,
)
from src.pipeline.init_db import init_db


# ── 辅助 ────────────────────────────────────────────────────

def _mem_db(tmp_path: Path) -> Path:
    db = tmp_path / "test.db"
    init_db(db)
    return db


def _sample_doc(tmp_path: Path) -> DocRecord:
    return DocRecord(
        standard_id="TEST-STD-001",
        title="测试标准",
        file_path=str(tmp_path / "dummy.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="R,K",
    )


def _make_chunks(standard_id: str, n: int = 3) -> list[ChunkRecord]:
    return [
        ChunkRecord(
            uri=_make_uri(standard_id, f"第{i+1}章"),
            standard_id=standard_id,
            section_path=f"第{i+1}章",
            fragment_text="A" * 200,
        )
        for i in range(n)
    ]


# ── URI 格式 ────────────────────────────────────────────────

def test_make_uri_basic():
    uri = _make_uri("DL-T722-2014", "第5章")
    assert uri == "doc://DL-T722-2014/第5章"


def test_make_uri_nested():
    uri = _make_uri("DL-T722-2014", "第5章/5.1")
    assert uri == "doc://DL-T722-2014/第5章/5.1"


# ── 文本分块 ────────────────────────────────────────────────

_SAMPLE_TEXT = """
5 判断方法

三比值法是一种常用的故障诊断方法，通过计算三个比值来判断故障类型。
具体步骤如下：第一步计算CH4/H2比值，第二步计算C2H2/C2H4比值，
第三步计算C2H4/C2H6比值，然后根据编码表查找故障类型。
变压器油中溶解气体的变化趋势是判断故障类型的重要依据。

5.1 三比值法

三比值法通过计算特定气体比值并对照表格来判断故障类型。该方法被DL/T 722-2014标准采纳。
判断步骤：（1）采集油样并进行色谱分析；（2）计算三个特征比值；（3）查表确定故障编码；
（4）根据编码查找对应故障类型；（5）结合设备历史数据综合判断。
"""


def test_split_sections_basic():
    chunks = _split_into_sections(_SAMPLE_TEXT, "TEST-001")
    assert len(chunks) >= 2


def test_split_sections_have_uri():
    chunks = _split_into_sections(_SAMPLE_TEXT, "TEST-001")
    for chunk in chunks:
        assert chunk.uri.startswith("doc://TEST-001/")


def test_split_chunk_size_bounds():
    # 生成超长文本
    long_text = "5.1 测试章节\n" + "X" * 5000
    chunks = _split_into_sections(long_text, "TEST-001")
    for chunk in chunks:
        assert len(chunk.fragment_text) >= 50
        assert len(chunk.fragment_text) <= 3000


def test_split_no_headings_fallback():
    plain = "A" * 500
    chunks = _split_into_sections(plain, "TEST-001")
    assert len(chunks) >= 1
    for c in chunks:
        assert len(c.fragment_text) >= 50


def test_split_skips_tiny_blocks():
    from src.pipeline.chunk_filter import filter_chunks
    text = "5 范围\n" + "X" * 10 + "\n5.1 方法\n" + "Y" * 200
    # splitter 现在允许 >= _MIN_RAW_CHUNK(10) 的块通过，由 filter_chunks 过滤
    raw = _split_into_sections(text, "TEST-001")
    chunks = filter_chunks(raw)
    for c in chunks:
        assert len(c.fragment_text) >= 50


def test_split_markdown_into_sections():
    md_text = "# 第一章 总则\n" + "A" * 120 + "\n## 1.1 范围\n" + "B" * 120 + "\n# 第二章 要求\n" + "C" * 120
    chunks = _split_markdown_into_sections(md_text, "TEST-STD")
    
    assert len(chunks) == 3
    assert chunks[0].section_path == "第一章 总则"
    assert "A" * 120 in chunks[0].fragment_text
    assert chunks[1].section_path == "1.1 范围"
    assert chunks[2].section_path == "第二章 要求"


def test_is_text_unusable_for_watermark_dump():
    noisy = (
        "标准分享网 www.bzfxw.com 免费下载\n"
        "www.bzfxw.com\n"
        "\x0cwww.bzfxw.com\n"
        "标准分享网 www.bzfxw.com 免费下载\n"
    )
    assert _is_text_unusable(noisy) is True


def test_extract_via_markitdown_forced_ocr(monkeypatch, tmp_path):
    doc = DocRecord(
        standard_id="GB1094-1-2013",
        title="总则",
        file_path=str(tmp_path / "dummy.pdf"),
        doc_type="pdf",
    )
    Path(doc.file_path).write_bytes(b"%PDF-1.4")

    class _FakeResult:
        text_content = "这是一段看似可用但应被强制 OCR 的文本。"

    class _FakeMarkItDown:
        def __init__(self, *args, **kwargs):
            pass

        def convert(self, file_path: str):
            return _FakeResult()

    monkeypatch.setitem(
        sys.modules,
        "markitdown",
        types.SimpleNamespace(MarkItDown=_FakeMarkItDown),
    )
    import openai
    monkeypatch.setattr(openai, "OpenAI", lambda *a, **kw: None)
    monkeypatch.setattr(cb, "extract_via_ocr", lambda d: _make_chunks(d.standard_id, 2))

    chunks = extract_via_markitdown(doc)

    assert len(chunks) == 2
    assert chunks[0].uri.startswith("doc://GB1094-1-2013/")


def test_extract_via_markitdown_uses_ocr_for_empty_pdf(monkeypatch, tmp_path):
    doc = _sample_doc(tmp_path)
    Path(doc.file_path).write_bytes(b"%PDF-1.4")

    class _FakeResult:
        text_content = ""

    class _FakeMarkItDown:
        def __init__(self, *args, **kwargs):
            pass

        def convert(self, file_path: str):
            return _FakeResult()

    monkeypatch.setitem(
        sys.modules,
        "markitdown",
        types.SimpleNamespace(MarkItDown=_FakeMarkItDown),
    )
    import openai
    monkeypatch.setattr(openai, "OpenAI", lambda *a, **kw: None)
    monkeypatch.setattr(cb, "extract_via_ocr", lambda d: _make_chunks(d.standard_id, 3))

    chunks = extract_via_markitdown(doc)

    assert len(chunks) == 3


# ── index_doc ───────────────────────────────────────────────

def test_index_doc_writes_registry(tmp_path):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)
    chunks = _make_chunks(doc.standard_id, n=4)

    count = index_doc(db, doc, chunks)

    assert count == 4
    conn = sqlite3.connect(db)
    row = conn.execute(
        "SELECT standard_id, chunk_count FROM doc_registry WHERE standard_id=?",
        (doc.standard_id,),
    ).fetchone()
    conn.close()
    assert row is not None
    assert row[0] == doc.standard_id
    assert row[1] == 4


def test_index_doc_writes_evidence(tmp_path):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)
    chunks = _make_chunks(doc.standard_id, n=3)

    index_doc(db, doc, chunks)

    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT uri FROM evidence_index WHERE doc_id IS NOT NULL"
    ).fetchall()
    conn.close()
    assert len(rows) == 3


def test_index_doc_idempotent(tmp_path):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)
    chunks = _make_chunks(doc.standard_id, n=2)

    index_doc(db, doc, chunks)
    index_doc(db, doc, chunks)  # 重复写

    conn = sqlite3.connect(db)
    count = conn.execute("SELECT COUNT(*) FROM doc_registry").fetchone()[0]
    conn.close()
    assert count == 1  # 只有一行，不重复插入


def test_index_doc_replaces_previous_chunks(tmp_path):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)

    index_doc(db, doc, _make_chunks(doc.standard_id, n=3))
    index_doc(
        db,
        doc,
        [
            ChunkRecord(
                uri=_make_uri(doc.standard_id, "重建后"),
                standard_id=doc.standard_id,
                section_path="重建后",
                fragment_text="B" * 200,
            )
        ],
    )

    conn = sqlite3.connect(db)
    rows = conn.execute(
        "SELECT uri FROM evidence_index WHERE doc_id IS NOT NULL ORDER BY uri"
    ).fetchall()
    conn.close()
    assert rows == [(f"doc://{doc.standard_id}/重建后",)]


def test_index_doc_uri_format(tmp_path):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)
    chunks = _make_chunks(doc.standard_id)

    index_doc(db, doc, chunks)

    conn = sqlite3.connect(db)
    uris = [r[0] for r in conn.execute("SELECT uri FROM evidence_index").fetchall()]
    conn.close()
    for uri in uris:
        assert uri.startswith(f"doc://{doc.standard_id}/")


# ── build_corpus ────────────────────────────────────────────

def test_build_corpus_returns_summary(tmp_path, monkeypatch):
    db = _mem_db(tmp_path)
    doc = _sample_doc(tmp_path)

    # monkeypatch 掉提取逻辑，返回固定 chunks
    monkeypatch.setattr(cb, "extract_via_markitdown", lambda d: _make_chunks(d.standard_id, 5))

    results = build_corpus(db, [doc])

    assert doc.standard_id in results
    assert results[doc.standard_id] == 5


def test_build_corpus_bad_file_returns_zero(tmp_path, monkeypatch):
    db = _mem_db(tmp_path)
    doc = DocRecord("BAD-STD", "坏文件", "/nonexistent.pdf", "pdf")

    results = build_corpus(db, [doc])

    assert results["BAD-STD"] == 0
