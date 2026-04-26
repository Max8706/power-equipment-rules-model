"""抽取 Agent：从 evidence_index 读取文本块，调用 LLM 抽取 OWL 三元组，写入 extraction_results。

运行方式：
    cd D:\\个人知识库\\project\\数字孪生规则模型-知识底座构建
    python -m src.pipeline.extract_agent --std GB1094-1-2013 --limit 5
"""
import argparse
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from dotenv import load_dotenv

load_dotenv()

_CONFIDENCE_RE = re.compile(r"bdt:confidence\s+(0\.\d+|1\.0|1)")


@dataclass(frozen=True)
class ExtractionResult:
    chunk_uri: str
    extractor: str
    is_valid: bool
    confidence: float
    status: str  # "valid" | "invalid" | "skipped"


@dataclass(frozen=True)
class ExtractionSummary:
    standard_id: str
    total_chunks: int
    skipped: int
    attempted: int
    valid: int
    invalid: int
    avg_confidence: float


def read_chunks(
    db_path: Path,
    standard_id: str,
    skip_scanned: bool = True,
) -> list[dict]:
    """从 evidence_index 读取指定文档的块，可选过滤 [SCANNED_PAGE]。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT uri, section_path, fragment_text FROM evidence_index "
            "WHERE uri LIKE ? ORDER BY uri",
            (f"doc://{standard_id}/%",),
        ).fetchall()
    finally:
        conn.close()

    chunks = []
    for uri, section_path, fragment_text in rows:
        if skip_scanned and fragment_text and fragment_text.startswith("[SCANNED_PAGE]"):
            continue
        chunks.append({
            "uri": uri,
            "section_path": section_path or "",
            "fragment_text": fragment_text or "",
        })
    return chunks


def validate_turtle(turtle_text: str) -> tuple[bool, float]:
    """用 rdflib 解析 Turtle，返回 (is_valid, avg_confidence)。

    avg_confidence 从 bdt:confidence 字面量中提取均值；无法解析时返回 0.0。
    """
    stripped = turtle_text.strip()
    if not stripped:
        return False, 0.0
    try:
        from rdflib import Graph
        g = Graph()
        g.parse(data=stripped, format="turtle")
    except Exception:
        return False, 0.0

    matches = _CONFIDENCE_RE.findall(stripped)
    if not matches:
        return True, 0.0
    avg = sum(float(v) for v in matches) / len(matches)
    return True, round(avg, 4)


def _write_result(
    db_path: Path,
    chunk_uri: str,
    extractor: str,
    turtle_text: str,
    is_valid: bool,
    confidence: float,
) -> None:
    status = "valid" if is_valid else "invalid"
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """INSERT INTO extraction_results
               (chunk_uri, extractor, turtle_text, is_valid, confidence, status)
               VALUES (?,?,?,?,?,?)""",
            (chunk_uri, extractor, turtle_text, int(is_valid), confidence, status),
        )
        conn.commit()
    finally:
        conn.close()


def extract_one(
    db_path: Path,
    chunk: dict,
    standard_id: str,
    dimension: str,
    llm_caller: Optional[Callable[[str, str], str]] = None,
) -> ExtractionResult:
    """对单块执行抽取 + 验证 + 写库。

    llm_caller 为可注入的 LLM 调用函数（测试时可 mock）；
    默认使用 src.pipeline.llm_client.call_llm。
    """
    from .prompts import (
        get_dimension_for_standard,
        render_diagnostic_prompt,
        render_maintenance_prompt,
        render_monitoring_qty_prompt,
        select_extractor,
    )

    if llm_caller is None:
        from .llm_client import call_llm as llm_caller  # type: ignore[assignment]

    chunk_uri = chunk["uri"]
    section = chunk["section_path"]
    text = chunk["fragment_text"]

    dim = dimension or get_dimension_for_standard(db_path, standard_id)
    extractor_type = select_extractor(dim)

    render_fn = {
        "monitoring_qty": render_monitoring_qty_prompt,
        "diagnostic": render_diagnostic_prompt,
        "maintenance": render_maintenance_prompt,
    }.get(extractor_type, render_monitoring_qty_prompt)

    system, user = render_fn(chunk_uri, standard_id, section, text)
    raw_turtle = llm_caller(system, user)

    is_valid, confidence = validate_turtle(raw_turtle)
    _write_result(db_path, chunk_uri, extractor_type, raw_turtle, is_valid, confidence)

    return ExtractionResult(
        chunk_uri=chunk_uri,
        extractor=extractor_type,
        is_valid=is_valid,
        confidence=confidence,
        status="valid" if is_valid else "invalid",
    )


def run_extraction(
    db_path: Path,
    standard_id: str,
    limit: Optional[int] = None,
    llm_caller: Optional[Callable[[str, str], str]] = None,
    skip_uris: Optional[set] = None,
) -> ExtractionSummary:
    """批量抽取指定文档的所有块（或前 limit 块）。"""
    from .prompts import get_dimension_for_standard

    dimension = get_dimension_for_standard(db_path, standard_id)

    all_chunks_raw = _read_all_including_scanned(db_path, standard_id)
    total = len(all_chunks_raw)
    skipped = sum(
        1 for c in all_chunks_raw
        if c["fragment_text"].startswith("[SCANNED_PAGE]")
    )

    chunks = [
        c for c in all_chunks_raw
        if not c["fragment_text"].startswith("[SCANNED_PAGE]")
        and (skip_uris is None or c["uri"] not in skip_uris)
    ]
    if limit is not None:
        chunks = chunks[:limit]

    results: list[ExtractionResult] = []
    for chunk in chunks:
        print(f"  抽取: {chunk['uri'][:80]}")
        result = extract_one(db_path, chunk, standard_id, dimension, llm_caller)
        status_icon = "✓" if result.is_valid else "✗"
        print(f"    {status_icon} {result.extractor} conf={result.confidence:.2f}")
        results.append(result)

    valid_results = [r for r in results if r.is_valid]
    avg_conf = (
        sum(r.confidence for r in valid_results) / len(valid_results)
        if valid_results else 0.0
    )

    return ExtractionSummary(
        standard_id=standard_id,
        total_chunks=total,
        skipped=skipped,
        attempted=len(results),
        valid=len(valid_results),
        invalid=len(results) - len(valid_results),
        avg_confidence=round(avg_conf, 4),
    )


def _read_all_including_scanned(db_path: Path, standard_id: str) -> list[dict]:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT uri, section_path, fragment_text FROM evidence_index "
            "WHERE uri LIKE ? ORDER BY uri",
            (f"doc://{standard_id}/%",),
        ).fetchall()
    finally:
        conn.close()
    return [
        {"uri": uri, "section_path": sp or "", "fragment_text": ft or ""}
        for uri, sp, ft in rows
    ]


def _main() -> None:
    parser = argparse.ArgumentParser(description="运行 LLM 抽取 Agent")
    parser.add_argument("--std", required=True, help="standard_id，如 GB1094-1-2013")
    parser.add_argument("--limit", type=int, default=None, help="最多处理块数（调试用）")
    parser.add_argument(
        "--db", default="data/evidence/doc_index.db", help="DB 路径"
    )
    args = parser.parse_args()

    db_path = Path(args.db)
    print(f"抽取目标：{args.std}  DB：{db_path}  limit={args.limit}")

    summary = run_extraction(db_path, args.std, limit=args.limit)

    print("\n=== 抽取结果 ===")
    print(f"  文档：{summary.standard_id}")
    print(f"  总块数：{summary.total_chunks}（跳过扫描件：{summary.skipped}）")
    print(f"  尝试：{summary.attempted}  有效：{summary.valid}  无效：{summary.invalid}")
    print(f"  平均 confidence：{summary.avg_confidence:.3f}")


if __name__ == "__main__":
    _main()
