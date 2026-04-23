"""语料库构建器：从 PDF / DOCX 提取文本，分块，写入 evidence_index。

Evidence URI 格式：doc://<standard_id>/<section_path>
"""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

# 章节标题识别正则（按匹配优先级排列）
_SECTION_RE = re.compile(
    r"(?m)^("
    r"第[一二三四五六七八九十百\d]+章"   # 第1章 / 第一章
    r"|第[一二三四五六七八九十百\d]+节"  # 第2节
    r"|\d+\.\d+\.\d+\s+\S"             # 5.1.1 三比值法
    r"|\d+\.\d+\s+\S"                  # 5.1 方法
    r"|\d+\s+[^\d\s]"                  # 5 总则
    r")"
)

_MIN_CHUNK = 100
_MAX_CHUNK = 3000


@dataclass(frozen=True)
class DocRecord:
    standard_id: str
    title: str
    file_path: str
    doc_type: str       # "pdf" | "docx"
    priority: int = 2   # 1=P1, 2=P2
    dimension: str = "" # "R,K" / "S,St"


@dataclass(frozen=True)
class ChunkRecord:
    uri: str
    standard_id: str
    section_path: str
    fragment_text: str
    page_num: Optional[int] = None


def _make_uri(standard_id: str, section_path: str) -> str:
    return f"doc://{standard_id}/{section_path}"


def _split_into_sections(full_text: str, standard_id: str) -> list[ChunkRecord]:
    """按章节标题将全文切成 ChunkRecord 列表。"""
    chunks: list[ChunkRecord] = []
    positions = [m.start() for m in _SECTION_RE.finditer(full_text)]

    if not positions:
        # 无结构标题，按固定长度切块
        for i in range(0, len(full_text), _MAX_CHUNK):
            block = full_text[i : i + _MAX_CHUNK].strip()
            if len(block) >= _MIN_CHUNK:
                section = f"block-{i // _MAX_CHUNK + 1}"
                chunks.append(ChunkRecord(
                    uri=_make_uri(standard_id, section),
                    standard_id=standard_id,
                    section_path=section,
                    fragment_text=block,
                ))
        return chunks

    # 按标题位置切分
    boundaries = positions + [len(full_text)]
    for idx, start in enumerate(positions):
        end = boundaries[idx + 1]
        block = full_text[start:end].strip()

        # 提取标题作为 section_path
        first_line = block.split("\n", 1)[0].strip()
        section_path = re.sub(r"\s+", " ", first_line)[:60]

        # 超长块继续切片
        if len(block) <= _MAX_CHUNK:
            if len(block) >= _MIN_CHUNK:
                chunks.append(ChunkRecord(
                    uri=_make_uri(standard_id, section_path),
                    standard_id=standard_id,
                    section_path=section_path,
                    fragment_text=block,
                ))
        else:
            for sub_i, sub_start in enumerate(range(0, len(block), _MAX_CHUNK)):
                sub_block = block[sub_start : sub_start + _MAX_CHUNK].strip()
                if len(sub_block) >= _MIN_CHUNK:
                    sub_section = f"{section_path}/p{sub_i + 1}"
                    chunks.append(ChunkRecord(
                        uri=_make_uri(standard_id, sub_section),
                        standard_id=standard_id,
                        section_path=sub_section,
                        fragment_text=sub_block,
                    ))

    return chunks


def extract_chunks_pdf(doc: DocRecord) -> list[ChunkRecord]:
    """提取 PDF 文本并分块，策略：pdfplumber → OCR 回退。

    1. 先用 pdfplumber 提取文本层（对 CJK 字体友好）。
    2. 若文本量不足或中文字符比例低于阈值（字体映射损坏），
       自动回退到 PaddleOCR 重新识别。
    3. OCR 也无法提取时生成 [SCANNED_PAGE] 占位块。
    """
    import pdfplumber

    from .ocr_extractor import PaddleOCR, merge_page_results, ocr_pdf_pages

    pages_text: list[str] = []
    with pdfplumber.open(doc.file_path) as pdf:
        page_count = len(pdf.pages)
        for page in pdf.pages:
            text = page.extract_text(x_tolerance=3, y_tolerance=3) or ""
            pages_text.append(text)

    full_text = "\n".join(pages_text)

    if _is_text_unusable(full_text, page_count):
        if PaddleOCR is not None:
            print(f"    → 文本层不可用，启动 OCR（{doc.standard_id}）")
            ocr_results = ocr_pdf_pages(Path(doc.file_path))
            full_text = merge_page_results(ocr_results)
            if not full_text.strip():
                return _scanned_placeholders(doc, page_count)
        else:
            return _scanned_placeholders(doc, page_count)

    return _split_into_sections(full_text, doc.standard_id)


def _is_text_unusable(text: str, page_count: int) -> bool:
    """文本量不足，或中文字符比例低于 20%（字体映射损坏）。"""
    if len(text) < page_count * 50:
        return True
    cjk_count = sum(1 for ch in text if "一" <= ch <= "鿿")
    return len(text) > 0 and cjk_count / len(text) < 0.20


def _scanned_placeholders(doc: DocRecord, page_count: int) -> list[ChunkRecord]:
    """OCR 不可用时的兜底：每页生成占位块。"""
    return [
        ChunkRecord(
            uri=_make_uri(doc.standard_id, f"page-{i + 1}"),
            standard_id=doc.standard_id,
            section_path=f"page-{i + 1}",
            fragment_text=(
                f"[SCANNED_PAGE] {doc.title} 第{i + 1}页，"
                f"共{page_count}页。该文档为扫描图像，需 OCR 后重新索引。"
            ),
            page_num=i + 1,
        )
        for i in range(page_count)
    ]


def extract_chunks_docx(doc: DocRecord) -> list[ChunkRecord]:
    """用 python-docx 提取段落，按 Heading 样式分块。"""
    from docx import Document

    document = Document(doc.file_path)
    sections: list[tuple[str, list[str]]] = []  # (heading, [paragraphs])
    current_heading = "前言"
    current_paras: list[str] = []

    for para in document.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        if para.style.name.startswith("Heading"):
            if current_paras:
                sections.append((current_heading, current_paras))
            current_heading = text[:60]
            current_paras = [text]
        else:
            current_paras.append(text)

    if current_paras:
        sections.append((current_heading, current_paras))

    chunks: list[ChunkRecord] = []
    for heading, paras in sections:
        block = "\n".join(paras).strip()
        section_path = re.sub(r"\s+", " ", heading)
        if len(block) < _MIN_CHUNK:
            continue
        if len(block) <= _MAX_CHUNK:
            chunks.append(ChunkRecord(
                uri=_make_uri(doc.standard_id, section_path),
                standard_id=doc.standard_id,
                section_path=section_path,
                fragment_text=block,
            ))
        else:
            for sub_i, sub_start in enumerate(range(0, len(block), _MAX_CHUNK)):
                sub_block = block[sub_start : sub_start + _MAX_CHUNK].strip()
                if len(sub_block) >= _MIN_CHUNK:
                    sub_section = f"{section_path}/p{sub_i + 1}"
                    chunks.append(ChunkRecord(
                        uri=_make_uri(doc.standard_id, sub_section),
                        standard_id=doc.standard_id,
                        section_path=sub_section,
                        fragment_text=sub_block,
                    ))
    return chunks


def index_doc(
    db_path: Path,
    doc: DocRecord,
    chunks: list[ChunkRecord],
) -> int:
    """写 doc_registry + evidence_index，返回实际写入块数。"""
    conn = sqlite3.connect(db_path)
    try:
        # 插入或更新 doc_registry
        conn.execute(
            """INSERT INTO doc_registry
               (standard_id, title, file_path, doc_type, priority, dimension, chunk_count)
               VALUES (?,?,?,?,?,?,?)
               ON CONFLICT(standard_id) DO UPDATE SET
                 chunk_count=excluded.chunk_count,
                 indexed_at=CURRENT_TIMESTAMP""",
            (doc.standard_id, doc.title, doc.file_path,
             doc.doc_type, doc.priority, doc.dimension, len(chunks)),
        )
        doc_id: int = conn.execute(
            "SELECT doc_id FROM doc_registry WHERE standard_id=?",
            (doc.standard_id,),
        ).fetchone()[0]

        written = 0
        for chunk in chunks:
            conn.execute(
                """INSERT OR REPLACE INTO evidence_index
                   (uri, source_file, section_path, fragment_text, doc_type, doc_id)
                   VALUES (?,?,?,?,?,?)""",
                (chunk.uri, doc.file_path, chunk.section_path,
                 chunk.fragment_text, doc.doc_type, doc_id),
            )
            written += 1

        conn.commit()
        return written
    finally:
        conn.close()


def build_corpus(
    db_path: Path,
    docs: list[DocRecord],
) -> dict[str, int]:
    """构建语料库，返回 {standard_id: chunk_count}。"""
    from .init_db import init_db
    init_db(db_path)

    results: dict[str, int] = {}
    for doc in docs:
        print(f"  处理: {doc.standard_id} ({doc.title})")
        try:
            if doc.doc_type == "pdf":
                chunks = extract_chunks_pdf(doc)
            elif doc.doc_type == "docx":
                chunks = extract_chunks_docx(doc)
            else:
                print(f"    跳过不支持的类型: {doc.doc_type}")
                continue

            count = index_doc(db_path, doc, chunks)
            results[doc.standard_id] = count
            print(f"    写入 {count} 块")
        except Exception as e:
            print(f"    ERROR: {e}")
            results[doc.standard_id] = 0

    return results
