"""回归测试：用 RAW/standards 真实 PDF/MD 文件验证中文提取无乱码。

全部标注 @pytest.mark.regression。
文件不存在时自动 skip（CI 兼容）。
不调用 NVIDIA API，仅用 pdfplumber + corpus_builder 私有函数。
"""
import pytest
import pdfplumber
from pathlib import Path

from src.pipeline.corpus_builder import (
    _is_text_unusable,
    _split_markdown_into_sections,
)

_STD_DIR = Path(r"D:\个人知识库\RAW\standards")

_DLT1540   = _STD_DIR / "DLT 1540-2016 油浸式交流电抗器（变压器）运行振动测量方法.pdf"
_QGDW_PDF  = _STD_DIR / "QGDW12355_4-2023智慧变电站技术规范 第4部分：数字化远传表计.pdf"
_QGDW_MD   = _STD_DIR / "QGDW12355_4-2023智慧变电站技术规范 第4部分：数字化远传表计.md"
_SGCC_SPEC = _STD_DIR / "南方电网110kV~500kV交流电力变压器技术规范书（通用部分）2026版V1.0.pdf"


def _pdf_text(path: Path, page_slice: slice = slice(0, 3)) -> str:
    with pdfplumber.open(str(path)) as pdf:
        return "\n".join(p.extract_text() or "" for p in pdf.pages[page_slice])


# ── DLT1540：扫描件 ───────────────────────────────────────────────

@pytest.mark.regression
def test_dlt1540_scanned_pdf_detected_as_unusable():
    """扫描件 PDF（无文字层）应被 _is_text_unusable 检测为不可用。"""
    if not _DLT1540.exists():
        pytest.skip(f"Test file not found: {_DLT1540}")

    text = _pdf_text(_DLT1540, slice(0, 5))
    assert _is_text_unusable(text), "扫描件应被判定为不可用文本"


# ── QGDW12355 PDF：编码异常 ───────────────────────────────────────

@pytest.mark.regression
def test_qgdw12355_pdf_detected_as_unusable():
    """编码异常（XFA/CID）PDF，CJK 比例过低，应被检测为不可用。"""
    if not _QGDW_PDF.exists():
        pytest.skip(f"Test file not found: {_QGDW_PDF}")

    text = _pdf_text(_QGDW_PDF, slice(0, 5))
    assert _is_text_unusable(text), "CID/XFA 编码异常 PDF 应被判定为不可用"


@pytest.mark.regression
def test_qgdw12355_pdf_no_garbled_chars():
    """QGDW12355 PDF 即使编码异常，也不应含 Unicode 替换字符（真正乱码的标志）。"""
    if not _QGDW_PDF.exists():
        pytest.skip(f"Test file not found: {_QGDW_PDF}")

    text = _pdf_text(_QGDW_PDF, slice(0, 5))
    assert "�" not in text, "不应含 Unicode 替换字符 \\ufffd"


# ── 南方电网规范 PDF：有效文字层 ─────────────────────────────────

@pytest.mark.regression
def test_sgcc_spec_content_pages_no_garbled_chars():
    """南方电网规范 PDF 内容页（第4-10页）不含乱码替换字符。核心回归点。"""
    if not _SGCC_SPEC.exists():
        pytest.skip(f"Test file not found: {_SGCC_SPEC}")

    text = _pdf_text(_SGCC_SPEC, slice(3, 10))
    assert "�" not in text, "内容页不应含 Unicode 替换字符（乱码回归检测）"


@pytest.mark.regression
def test_sgcc_spec_content_pages_high_cjk_ratio():
    """南方电网规范 PDF 内容页 CJK 比例应 > 50%（说明中文被正确提取）。"""
    if not _SGCC_SPEC.exists():
        pytest.skip(f"Test file not found: {_SGCC_SPEC}")

    text = _pdf_text(_SGCC_SPEC, slice(3, 10))
    cjk = sum(1 for c in text if "一" <= c <= "鿿")
    ratio = cjk / max(len(text), 1)
    assert ratio > 0.5, f"内容页 CJK 比例应 > 50%，实际={ratio:.1%}"


@pytest.mark.regression
def test_sgcc_spec_content_pages_is_usable():
    """南方电网规范 PDF 内容页文本应被 _is_text_unusable 判定为可用。"""
    if not _SGCC_SPEC.exists():
        pytest.skip(f"Test file not found: {_SGCC_SPEC}")

    text = _pdf_text(_SGCC_SPEC, slice(3, 10))
    assert not _is_text_unusable(text), "内容页应被判定为可用文本"


# ── QGDW12355 MD：Markdown 分段 ──────────────────────────────────

@pytest.mark.regression
def test_qgdw12355_md_splits_into_sections():
    """QGDW12355 Markdown 文件应被分成 ≥10 个小节，含预期中文关键词。"""
    if not _QGDW_MD.exists():
        pytest.skip(f"Test file not found: {_QGDW_MD}")

    md_text = _QGDW_MD.read_text(encoding="utf-8")
    chunks = _split_markdown_into_sections(md_text, "QGDW12355-4-2023")

    assert len(chunks) >= 10, f"应分出 ≥10 个小节，实际={len(chunks)}"

    all_text = " ".join(c.fragment_text for c in chunks)
    for kw in ("数字化远传表计", "智慧变电站", "技术要求"):
        assert kw in all_text, f"关键词 '{kw}' 应出现在分段结果中"
