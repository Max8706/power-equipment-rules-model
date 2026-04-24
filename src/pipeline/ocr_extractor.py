"""OCR 提取器：对扫描件 PDF 逐页渲染为图像，调用 PaddleOCR 识别中文文本。

使用方式：
    from src.pipeline.ocr_extractor import ocr_pdf_to_text
    text = ocr_pdf_to_text(Path("scan.pdf"))
"""
import re
import os
from dataclasses import dataclass
from pathlib import Path

# 禁用 OneDNN (MKLDNN) 以避免某些 CPU 上的 DLL/Filter 错误
os.environ["FLAGS_use_mkldnn"] = "0"

try:
    import paddle
    paddle.set_device('cpu')
except ImportError:
    paddle = None  # type: ignore

# 可选依赖，未安装时为 None，运行时报 ImportError（函数内检查）
try:
    import fitz  # pymupdf，用于 PDF→图像渲染
except ImportError:
    fitz = None  # type: ignore

try:
    from paddleocr import PaddleOCR
except ImportError:
    PaddleOCR = None  # type: ignore

# 水印/无效行过滤规则
_NOISE_PATTERNS = [
    re.compile(r"www\.\S+\.com", re.IGNORECASE),
    re.compile(r"标准分享网"),
    re.compile(r"免费下载"),
    re.compile(r"^\s*\d+\s*$"),        # 仅含数字的行（页码）
    re.compile(r"^[-—=\s]{3,}$"),      # 分隔线
]

_MIN_TEXT_LEN = 3  # 少于此长度视为无效页


@dataclass
class OcrResult:
    page_num: int
    text: str
    confidence: float

    @property
    def is_valid(self) -> bool:
        return len(self.text.strip()) >= _MIN_TEXT_LEN


def clean_ocr_text(raw: str) -> str:
    """清洗 OCR 输出：去水印行、空行、首尾空白。"""
    if not raw:
        return ""
    lines = raw.splitlines()
    cleaned = []
    for line in lines:
        stripped = line.strip()
        if not stripped:
            continue
        if any(pat.search(stripped) for pat in _NOISE_PATTERNS):
            continue
        cleaned.append(stripped)
    # 合并连续空行
    result = "\n".join(cleaned)
    result = re.sub(r"\n{3,}", "\n\n", result)
    return result


def merge_page_results(results: list[OcrResult]) -> str:
    """将多页 OcrResult 合并为整篇文本，跳过无效页。"""
    parts = [r.text for r in results if r.is_valid]
    return "\n".join(parts)


def ocr_pdf_pages(pdf_path: Path, dpi: int = 150) -> list[OcrResult]:
    """对 PDF 逐页渲染并 OCR，返回每页的 OcrResult。

    Args:
        pdf_path: PDF 文件路径。
        dpi: 渲染分辨率，150 适合大多数标准文档；扫描质量差时可调高到 200。
    """
    if fitz is None:
        raise ImportError("pymupdf 未安装，运行 pip install pymupdf")
    if PaddleOCR is None:
        raise ImportError("paddleocr 未安装，运行 pip install paddleocr paddlepaddle")

    ocr_engine = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False, use_gpu=False, enable_mkldnn=False)
    results: list[OcrResult] = []

    mat = fitz.Matrix(dpi / 72, dpi / 72)

    with fitz.open(str(pdf_path)) as pdf:
        for page_idx, page in enumerate(pdf):
            img_bytes = page.get_pixmap(matrix=mat).tobytes("png")
            raw_result = ocr_engine.ocr(img_bytes, cls=True)

            page_lines: list[tuple[str, float]] = []
            if raw_result and raw_result[0]:
                for line in raw_result[0]:
                    text: str = line[1][0]
                    conf: float = float(line[1][1])
                    page_lines.append((text, conf))

            if page_lines:
                raw_text = "\n".join(t for t, _ in page_lines)
                avg_conf = sum(c for _, c in page_lines) / len(page_lines)
                text = clean_ocr_text(raw_text)
            else:
                text = ""
                avg_conf = 0.0

            results.append(OcrResult(
                page_num=page_idx + 1,
                text=text,
                confidence=avg_conf,
            ))

    return results


def ocr_pdf_to_text(pdf_path: Path, dpi: int = 150) -> str:
    """一步完成：OCR PDF → 清洗 → 合并为整篇文本字符串。"""
    results = ocr_pdf_pages(pdf_path, dpi=dpi)
    return merge_page_results(results)
