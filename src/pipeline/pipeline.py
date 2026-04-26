"""三 Agent 流水线编排：抽取 → 校验 → 仲裁 → 导出。

运行方式：
    python -m src.pipeline.pipeline --std GB1094-1-2013 --limit 5
"""
import argparse
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from dotenv import load_dotenv

load_dotenv()


@dataclass(frozen=True)
class PipelineSummary:
    standard_id: str
    extracted: int
    valid_extracted: int
    validated: int
    needs_arb: int
    accepted: int
    rejected: int
    repaired: int
    exported: int


def run_pipeline(
    db_path: Path,
    standard_id: str,
    limit: Optional[int] = None,
    llm_caller: Optional[Callable[[str, str], str]] = None,
    skip_uris: Optional[set] = None,
) -> PipelineSummary:
    """运行完整三段流水线：抽取 → 校验 → 仲裁。"""
    from .arbitrate_agent import arbitrate_all
    from .extract_agent import run_extraction
    from .validate_agent import validate_all

    ext_summary = run_extraction(db_path, standard_id, limit=limit, llm_caller=llm_caller, skip_uris=skip_uris)
    val_summary = validate_all(db_path)
    arb_summary = arbitrate_all(db_path, llm_caller=llm_caller)

    return PipelineSummary(
        standard_id=standard_id,
        extracted=ext_summary.attempted,
        valid_extracted=ext_summary.valid,
        validated=val_summary["total"],
        needs_arb=val_summary["needs_arb"],
        accepted=arb_summary.get("accepted", 0),
        rejected=arb_summary.get("rejected", 0),
        repaired=arb_summary.get("repaired", 0),
        exported=0,
    )


def export_approved(db_path: Path, output_path: Path) -> int:
    """将通过校验/仲裁的三元组合并写入 Turtle 文件，返回三元组数。

    决策优先级：human_reviews > LLM arb。同一 result_id 只导出一次。
    """
    conn = sqlite3.connect(db_path)
    try:
        # 1. 人工审核已通过（优先）
        human_rows = conn.execute(
            """SELECT er.result_id, COALESCE(hr.turtle_text, er.turtle_text)
               FROM human_reviews hr
               JOIN extraction_results er ON er.result_id = hr.result_id
               WHERE hr.decision IN ('accept', 'repair')""",
        ).fetchall()
        reviewed_ids = {r[0] for r in human_rows}

        # 2. 自动通过（needs_arb=0），排除人工已审
        clean_rows = conn.execute(
            """SELECT er.result_id, er.turtle_text FROM extraction_results er
               JOIN validation_results vr ON vr.result_id = er.result_id
               WHERE vr.needs_arb=0""",
        ).fetchall()

        # 3. LLM 仲裁通过，排除人工已审
        arb_rows = conn.execute(
            """SELECT er.result_id, COALESCE(vr.arb_turtle, er.turtle_text)
               FROM extraction_results er
               JOIN validation_results vr ON vr.result_id = er.result_id
               WHERE vr.needs_arb=1 AND vr.arb_decision IN ('accept', 'repair')""",
        ).fetchall()
    finally:
        conn.close()

    seen: set[int] = set()
    all_turtles: list[str] = []
    for result_id, ttl in human_rows:
        if ttl and result_id not in seen:
            all_turtles.append(ttl)
            seen.add(result_id)
    for result_id, ttl in clean_rows + arb_rows:
        if ttl and result_id not in seen and result_id not in reviewed_ids:
            all_turtles.append(ttl)
            seen.add(result_id)
    if not all_turtles:
        return 0

    from rdflib import Graph

    merged = Graph()
    for ttl in all_turtles:
        try:
            merged.parse(data=ttl, format="turtle")
        except Exception:
            pass

    output_path.parent.mkdir(parents=True, exist_ok=True)
    merged.serialize(destination=str(output_path), format="turtle", encoding="utf-8")
    return len(merged)


def _main() -> None:
    parser = argparse.ArgumentParser(description="运行三 Agent 流水线")
    parser.add_argument("--std", required=True, help="standard_id")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--db", default="data/evidence/doc_index.db")
    parser.add_argument("--output", default="data/knowledge_base/extracted_triples.ttl")
    args = parser.parse_args()

    db_path = Path(args.db)
    out_path = Path(args.output)

    print(f"=== 三 Agent 流水线 std={args.std} limit={args.limit} ===")
    summary = run_pipeline(db_path, args.std, limit=args.limit)

    print(f"  抽取: {summary.extracted} 块 → 有效 {summary.valid_extracted}")
    print(f"  校验: {summary.validated} 条 → 需仲裁 {summary.needs_arb}")
    print(f"  仲裁: accept={summary.accepted} repair={summary.repaired} reject={summary.rejected}")

    exported = export_approved(db_path, out_path)
    print(f"  导出: {exported} 三元组 → {out_path}")


if __name__ == "__main__":
    _main()
