"""语料库构建器：使用 MarkItDown 将 PDF/DOCX 转换为 Markdown，分块，写入 evidence_index。

Evidence URI 格式：doc://<standard_id>/<section_path>
"""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_MIN_CHUNK = 50       # 保留供外部代码引用
_MIN_RAW_CHUNK = 10   # splitter 防空白门，真正过滤交给 chunk_filter
_MAX_CHUNK = 3000
_FORCE_OCR_IDS = {"GB1094-1-2013", "DL572-2010"}
_WATERMARK_PATTERNS = (
    re.compile(r"www\.\S+\.com", re.IGNORECASE),
    re.compile(r"标准分享网"),
    re.compile(r"免费下载"),
)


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


def _split_markdown_into_sections(full_text: str, standard_id: str) -> list[ChunkRecord]:
    """按 Markdown 标题将全文切成 ChunkRecord 列表。"""
    chunks: list[ChunkRecord] = []
    
    # 匹配 Markdown 标题行，如 # 标题，## 标题
    header_pattern = re.compile(r"^(#{1,6})\s+(.+)$", re.MULTILINE)
    
    matches = list(header_pattern.finditer(full_text))
    
    if not matches:
        # 无结构标题，按固定长度切块
        for i in range(0, len(full_text), _MAX_CHUNK):
            block = full_text[i : i + _MAX_CHUNK].strip()
            if len(block) >= _MIN_RAW_CHUNK:
                section = f"block-{i // _MAX_CHUNK + 1}"
                chunks.append(ChunkRecord(
                    uri=_make_uri(standard_id, section),
                    standard_id=standard_id,
                    section_path=section,
                    fragment_text=block,
                ))
        return chunks

    # 按标题位置切分
    boundaries = [m.start() for m in matches] + [len(full_text)]
    for idx, match in enumerate(matches):
        start = boundaries[idx]
        end = boundaries[idx + 1]
        title = match.group(2).strip()
        block = full_text[start:end].strip()

        # 预定义标题清洗
        section_path = re.sub(r"\s+", " ", title)[:60]

        if len(block) <= _MAX_CHUNK:
            if len(block) >= _MIN_RAW_CHUNK:
                chunks.append(ChunkRecord(
                    uri=_make_uri(standard_id, section_path),
                    standard_id=standard_id,
                    section_path=section_path,
                    fragment_text=block,
                ))
        else:
            for sub_i, sub_start in enumerate(range(0, len(block), _MAX_CHUNK)):
                sub_block = block[sub_start : sub_start + _MAX_CHUNK].strip()
                if len(sub_block) >= _MIN_RAW_CHUNK:
                    sub_section = f"{section_path}/p{sub_i + 1}"
                    chunks.append(ChunkRecord(
                        uri=_make_uri(standard_id, sub_section),
                        standard_id=standard_id,
                        section_path=sub_section,
                        fragment_text=sub_block,
                    ))

    return chunks


def _split_into_sections(full_text: str, standard_id: str) -> list[ChunkRecord]:
    """按常见中文/数字标题切块；无法识别时回退为定长分块。"""
    chunks: list[ChunkRecord] = []
    header_pattern = re.compile(
        r"^(?:(?:第[一二三四五六七八九十百千0-9]+[章节部分篇])|(?:[0-9]+(?:\.[0-9]+){0,3}))"
        r"[ \t:：、.\-）)]*[^\n]{0,80}$",
        re.MULTILINE,
    )

    matches = list(header_pattern.finditer(full_text))
    if not matches:
        return _split_markdown_into_sections(full_text, standard_id)

    boundaries = [m.start() for m in matches] + [len(full_text)]
    for idx, match in enumerate(matches):
        start = boundaries[idx]
        end = boundaries[idx + 1]
        title = re.sub(r"\s+", " ", match.group(0).strip())[:60]
        block = full_text[start:end].strip()
        if len(block) < _MIN_RAW_CHUNK:
            continue
        if len(block) <= _MAX_CHUNK:
            chunks.append(ChunkRecord(
                uri=_make_uri(standard_id, title),
                standard_id=standard_id,
                section_path=title,
                fragment_text=block,
            ))
            continue

        for sub_i, sub_start in enumerate(range(0, len(block), _MAX_CHUNK)):
            sub_block = block[sub_start: sub_start + _MAX_CHUNK].strip()
            if len(sub_block) < _MIN_RAW_CHUNK:
                continue
            sub_section = f"{title}/p{sub_i + 1}"
            chunks.append(ChunkRecord(
                uri=_make_uri(standard_id, sub_section),
                standard_id=standard_id,
                section_path=sub_section,
                fragment_text=sub_block,
            ))

    return chunks or _split_markdown_into_sections(full_text, standard_id)


def _scanned_placeholders(doc: DocRecord, page_count: int) -> list[ChunkRecord]:
    """兜底：每页生成占位块。"""
    if page_count == 0:
        # 尝试获取真实页数
        try:
            import fitz
            with fitz.open(doc.file_path) as pdf:
                page_count = len(pdf)
        except Exception:
            page_count = 1
            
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


def _is_text_unusable(text: str) -> bool:
    """检查文本是否不可用（乱码多）。"""
    stripped = text.strip()
    if not stripped:
        return True

    sample = stripped[:8000]
    total = len(sample)
    if total == 0:
        return True

    cjk_count = sum(1 for ch in sample if "\u4e00" <= ch <= "\u9fff")
    form_feed_count = sample.count("\x0c")
    watermark_hits = sum(len(pattern.findall(sample)) for pattern in _WATERMARK_PATTERNS)
    replacement_count = sample.count("\ufffd")

    if watermark_hits >= 3:
        return True
    if form_feed_count >= 3 and cjk_count / total < 0.25:
        return True
    if replacement_count / total > 0.01:
        return True
    return cjk_count / total < 0.12


def _write_text_snapshot(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _ocr_reason(doc: DocRecord, text: str) -> Optional[str]:
    if doc.doc_type.lower() != "pdf":
        return None
    if doc.standard_id in _FORCE_OCR_IDS:
        return "forced-standard"
    if not text.strip():
        return "empty-text"
    if _is_text_unusable(text):
        return "low-quality-text-layer"
    return None


def extract_via_ocr(doc: DocRecord) -> list[ChunkRecord]:
    """对 PDF 执行 OCR；失败时退回扫描件占位块。"""
    if not Path(doc.file_path).exists():
        print(f"      文件不存在，跳过: {doc.file_path}")
        return []
    md_path = Path("data/evidence/md") / f"{doc.standard_id}.md"
    try:
        from .ocr_extractor import ocr_pdf_to_text
        full_text = ocr_pdf_to_text(Path(doc.file_path))
    except ImportError as exc:
        print(f"      OCR 依赖不可用，退回占位块: {exc}")
        return _scanned_placeholders(doc, 0)
    except Exception as exc:
        print(f"      OCR 提取失败，退回占位块: {exc}")
        return _scanned_placeholders(doc, 0)

    _write_text_snapshot(md_path, full_text)
    if not full_text.strip():
        print("      OCR 结果为空，退回占位块")
        return _scanned_placeholders(doc, 0)
    from .chunk_filter import filter_chunks
    return filter_chunks(_split_into_sections(full_text, doc.standard_id))


def extract_via_markitdown(doc: DocRecord) -> list[ChunkRecord]:
    """使用 markitdown 提取文本，支持 OCR 和多格式转换。"""
    from markitdown import MarkItDown
    import os
    
    md_path = Path("data/evidence/md") / f"{doc.standard_id}.md"
    
    print(f"    → 正在使用 MarkItDown 转换: {doc.standard_id} ({doc.doc_type})")
    
    # 配置 LLM 客户端以支持 OCR (使用 NVIDIA GLM-5.1)
    from openai import OpenAI
    client = OpenAI(
        api_key=os.getenv("NVIDIA_API_KEY"),
        base_url=os.getenv("NVIDIA_API_BASE")
    )
    md = MarkItDown(llm_client=client, llm_model=os.getenv("NVIDIA_MODEL", "z-ai/glm-5.1"))
    
    try:
        result = md.convert(doc.file_path)
        full_text = result.text_content or ""
        _write_text_snapshot(md_path, full_text)

        reason = _ocr_reason(doc, full_text)
        if reason is not None:
            print(f"      文本层不可用，切换 OCR: {reason}")
            return extract_via_ocr(doc)

        from .chunk_filter import filter_chunks
        return filter_chunks(_split_markdown_into_sections(full_text, doc.standard_id))
    except Exception as e:
        print(f"      MarkItDown 转换失败: {e}")
        if doc.doc_type.lower() == "pdf":
            print("      尝试使用 OCR 回退")
            return extract_via_ocr(doc)
        return _scanned_placeholders(doc, 0)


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

        conn.execute("DELETE FROM evidence_index WHERE doc_id=?", (doc_id,))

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

    # MarkItDown 支持的扩展名
    SUPPORTED_EXTS = (".pdf", ".docx", ".doc", ".pptx", ".ppt", ".xlsx", ".xls", ".csv", ".jpg", ".png", ".jpeg")

    results: dict[str, int] = {}
    for doc in docs:
        print(f"  处理: {doc.standard_id} ({doc.title})")
        try:
            ext = Path(doc.file_path).suffix.lower()
            if ext == ".md":
                from .chunk_filter import filter_chunks
                full_text = Path(doc.file_path).read_text(encoding="utf-8")
                chunks = filter_chunks(_split_markdown_into_sections(full_text, doc.standard_id))
            elif ext in SUPPORTED_EXTS:
                chunks = extract_via_markitdown(doc)
            else:
                print(f"    跳过不支持的扩展名: {ext}")
                continue

            count = index_doc(db_path, doc, chunks)
            results[doc.standard_id] = count
            print(f"    写入 {count} 块")
        except Exception as e:
            print(f"    ERROR: {e}")
            results[doc.standard_id] = 0

    return results
