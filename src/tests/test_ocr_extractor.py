"""测试 OCR 提取器（全部 mock，不调用真实 OCR，不消耗算力）。"""
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from src.pipeline.ocr_extractor import (
    OcrResult,
    clean_ocr_text,
    merge_page_results,
    ocr_pdf_pages,
)


# ---------------------------------------------------------------------------
# clean_ocr_text
# ---------------------------------------------------------------------------

class TestCleanOcrText:
    def test_removes_watermark_lines(self):
        raw = "标准分享网 www.bzfxw.com 免费下载\n变压器运行规程\n第1章 总则"
        result = clean_ocr_text(raw)
        assert "bzfxw" not in result
        assert "变压器运行规程" in result

    def test_removes_blank_lines(self):
        raw = "第一行\n\n\n第二行"
        result = clean_ocr_text(raw)
        assert "\n\n\n" not in result

    def test_strips_trailing_whitespace(self):
        raw = "  变压器  \n  绕组  "
        result = clean_ocr_text(raw)
        assert result == "变压器\n绕组"

    def test_empty_string_returns_empty(self):
        assert clean_ocr_text("") == ""

    def test_preserves_chinese_numbers_and_punctuation(self):
        raw = "3.1 变压器额定电压为110kV，容量50MVA。"
        result = clean_ocr_text(raw)
        assert "3.1" in result
        assert "110kV" in result
        assert "50MVA" in result


# ---------------------------------------------------------------------------
# OcrResult dataclass
# ---------------------------------------------------------------------------

class TestOcrResult:
    def test_is_valid_when_text_nonempty(self):
        r = OcrResult(page_num=1, text="变压器运行规程", confidence=0.95)
        assert r.is_valid is True

    def test_is_invalid_when_text_empty(self):
        r = OcrResult(page_num=1, text="", confidence=0.0)
        assert r.is_valid is False

    def test_is_invalid_when_text_too_short(self):
        r = OcrResult(page_num=1, text="AB", confidence=0.9)
        assert r.is_valid is False

    def test_stores_page_num_and_confidence(self):
        r = OcrResult(page_num=5, text="第五章内容", confidence=0.87)
        assert r.page_num == 5
        assert r.confidence == pytest.approx(0.87)


# ---------------------------------------------------------------------------
# merge_page_results
# ---------------------------------------------------------------------------

class TestMergePageResults:
    def test_joins_valid_pages(self):
        results = [
            OcrResult(1, "第一章 总则", 0.9),
            OcrResult(2, "第二章 运行", 0.85),
        ]
        text = merge_page_results(results)
        assert "第一章 总则" in text
        assert "第二章 运行" in text

    def test_skips_invalid_pages(self):
        results = [
            OcrResult(1, "有效文本", 0.9),
            OcrResult(2, "", 0.0),   # invalid
            OcrResult(3, "另一段有效文本", 0.88),
        ]
        text = merge_page_results(results)
        assert "有效文本" in text
        assert "另一段有效文本" in text

    def test_empty_list_returns_empty(self):
        assert merge_page_results([]) == ""

    def test_separator_between_pages(self):
        results = [OcrResult(1, "第一页", 0.9), OcrResult(2, "第二页", 0.9)]
        text = merge_page_results(results)
        assert "\n" in text


# ---------------------------------------------------------------------------
# ocr_pdf_pages (mock PaddleOCR)
# ---------------------------------------------------------------------------

class TestOcrPdfPages:
    def _make_paddle_result(self, lines: list[str]) -> list:
        """构造 PaddleOCR 返回格式：list[list[tuple[box, (text, conf)]]]"""
        page_result = []
        for line in lines:
            box = [[0, 0], [100, 0], [100, 20], [0, 20]]
            page_result.append([box, (line, 0.95)])
        return [page_result]

    @patch("src.pipeline.ocr_extractor.PaddleOCR")
    @patch("src.pipeline.ocr_extractor.fitz")
    def test_returns_ocr_results_for_each_page(self, mock_fitz, mock_paddle_cls):
        # 模拟 fitz 打开 PDF，2 页
        mock_pdf = MagicMock()
        mock_pdf.page_count = 2
        mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
        mock_pdf.__exit__ = MagicMock(return_value=False)
        mock_page = MagicMock()
        mock_page.get_pixmap.return_value.tobytes.return_value = b"fake_image_bytes"
        mock_pdf.__iter__ = MagicMock(return_value=iter([mock_page, mock_page]))
        mock_fitz.open.return_value = mock_pdf

        # 模拟 PaddleOCR 返回结果
        mock_ocr = MagicMock()
        mock_ocr.ocr.return_value = self._make_paddle_result(["变压器运行规程", "第1章 总则"])
        mock_paddle_cls.return_value = mock_ocr

        results = ocr_pdf_pages(Path("dummy.pdf"))

        assert len(results) == 2
        assert all(isinstance(r, OcrResult) for r in results)
        assert results[0].page_num == 1
        assert results[1].page_num == 2

    @patch("src.pipeline.ocr_extractor.PaddleOCR")
    @patch("src.pipeline.ocr_extractor.fitz")
    def test_handles_empty_page(self, mock_fitz, mock_paddle_cls):
        mock_pdf = MagicMock()
        mock_pdf.page_count = 1
        mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
        mock_pdf.__exit__ = MagicMock(return_value=False)
        mock_page = MagicMock()
        mock_page.get_pixmap.return_value.tobytes.return_value = b"fake"
        mock_pdf.__iter__ = MagicMock(return_value=iter([mock_page]))
        mock_fitz.open.return_value = mock_pdf

        mock_ocr = MagicMock()
        mock_ocr.ocr.return_value = [[]]   # 空页
        mock_paddle_cls.return_value = mock_ocr

        results = ocr_pdf_pages(Path("dummy.pdf"))
        assert len(results) == 1
        assert results[0].is_valid is False

    @patch("src.pipeline.ocr_extractor.PaddleOCR")
    @patch("src.pipeline.ocr_extractor.fitz")
    def test_confidence_is_averaged_from_lines(self, mock_fitz, mock_paddle_cls):
        mock_pdf = MagicMock()
        mock_pdf.page_count = 1
        mock_pdf.__enter__ = MagicMock(return_value=mock_pdf)
        mock_pdf.__exit__ = MagicMock(return_value=False)
        mock_page = MagicMock()
        mock_page.get_pixmap.return_value.tobytes.return_value = b"fake"
        mock_pdf.__iter__ = MagicMock(return_value=iter([mock_page]))
        mock_fitz.open.return_value = mock_pdf

        box = [[0, 0], [100, 0], [100, 20], [0, 20]]
        page_result = [
            [box, ("第一行文本", 0.80)],
            [box, ("第二行文本", 0.90)],
        ]
        mock_ocr = MagicMock()
        mock_ocr.ocr.return_value = [page_result]
        mock_paddle_cls.return_value = mock_ocr

        results = ocr_pdf_pages(Path("dummy.pdf"))
        assert results[0].confidence == pytest.approx(0.85)
