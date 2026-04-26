"""批量运行三 Agent 流水线并生成指标报告。

运行方式：
    python -m src.pipeline.batch_runner --dry-run
    python -m src.pipeline.batch_runner --limit-per-std 5 --report outputs/report.md
"""
import argparse
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from dotenv import load_dotenv

load_dotenv()

_TOKENS_PER_CHUNK_EXTRACT = 2000
_TOKENS_PER_CHUNK_ARB = 1500
_ARB_RATE = 0.3


@dataclass(frozen=True)
class BatchRunReport:
    total_pending_chunks: int
    processed_chunks: int
    standards_processed: int
    dry_run: bool
    started_at: str
    finished_at: str


def list_standards(db_path: Path) -> list:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT standard_id FROM doc_registry ORDER BY standard_id").fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows]


def get_pending_uris(db_path: Path, standard_id: str) -> list:
    conn = sqlite3.connect(db_path)
    try:
        all_uris = {
            r[0]
            for r in conn.execute(
                "SELECT uri FROM evidence_index WHERE uri LIKE ?",
                (f"doc://{standard_id}/%",),
            ).fetchall()
        }
        done_uris = {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT chunk_uri FROM extraction_results WHERE chunk_uri LIKE ?",
                (f"doc://{standard_id}/%",),
            ).fetchall()
        }
    finally:
        conn.close()
    return sorted(all_uris - done_uris)


def get_done_uris(db_path: Path, standard_id: str) -> set:
    conn = sqlite3.connect(db_path)
    try:
        return {
            r[0]
            for r in conn.execute(
                "SELECT DISTINCT chunk_uri FROM extraction_results WHERE chunk_uri LIKE ?",
                (f"doc://{standard_id}/%",),
            ).fetchall()
        }
    finally:
        conn.close()


def estimate_cost(pending_chunks: int) -> dict:
    llm_calls = int(pending_chunks * (1 + _ARB_RATE))
    tokens = pending_chunks * _TOKENS_PER_CHUNK_EXTRACT + int(
        pending_chunks * _ARB_RATE * _TOKENS_PER_CHUNK_ARB
    )
    return {
        "pending_chunks": pending_chunks,
        "llm_calls": llm_calls,
        "estimated_tokens": tokens,
    }


def run_batch(
    db_path: Path,
    standards: Optional[list] = None,
    dry_run: bool = False,
    skip_existing: bool = True,
    limit_per_std: Optional[int] = None,
    llm_caller: Optional[Callable] = None,
) -> BatchRunReport:
    started_at = datetime.now().isoformat(timespec="seconds")

    if standards is None:
        standards = list_standards(db_path)

    total_pending = 0
    processed = 0

    for std_id in standards:
        if skip_existing:
            pending = get_pending_uris(db_path, std_id)
        else:
            conn = sqlite3.connect(db_path)
            try:
                pending = [
                    r[0]
                    for r in conn.execute(
                        "SELECT uri FROM evidence_index WHERE uri LIKE ?",
                        (f"doc://{std_id}/%",),
                    ).fetchall()
                ]
            finally:
                conn.close()

        if limit_per_std is not None:
            pending = pending[:limit_per_std]

        total_pending += len(pending)

        if dry_run or not pending:
            continue

        from .pipeline import run_pipeline
        done_uris = get_done_uris(db_path, std_id) if skip_existing else None
        summary = run_pipeline(
            db_path,
            std_id,
            limit=len(pending),
            llm_caller=llm_caller,
            skip_uris=done_uris,
        )
        processed += summary.extracted

    finished_at = datetime.now().isoformat(timespec="seconds")
    return BatchRunReport(
        total_pending_chunks=total_pending,
        processed_chunks=processed,
        standards_processed=len(standards),
        dry_run=dry_run,
        started_at=started_at,
        finished_at=finished_at,
    )


def _main() -> None:
    parser = argparse.ArgumentParser(description="批量运行三 Agent 流水线")
    parser.add_argument("--standards", default=None, help="逗号分隔的 standard_id 列表（省略=全部）")
    parser.add_argument("--dry-run", action="store_true", help="仅估算，不调用 LLM")
    parser.add_argument("--limit-per-std", type=int, default=None)
    parser.add_argument("--no-skip-existing", action="store_true", help="强制重跑已处理块")
    parser.add_argument("--db", default="data/evidence/doc_index.db")
    parser.add_argument("--output", default="data/knowledge_base/extracted_triples.ttl")
    parser.add_argument("--report", default=None, help="报告输出路径（Markdown）")
    parser.add_argument("--sample", type=int, default=0, help="导出专家抽样 CSV 条数")
    args = parser.parse_args()

    db_path = Path(args.db)
    stds = [s.strip() for s in args.standards.split(",")] if args.standards else None
    skip_existing = not args.no_skip_existing

    if args.dry_run:
        all_stds = stds or list_standards(db_path)
        total_pending = sum(len(get_pending_uris(db_path, s)) for s in all_stds)
        est = estimate_cost(total_pending)
        print("=== 批量运行预估 (dry-run) ===")
        print(f"  待处理标准数：{len(all_stds)}")
        print(f"  待处理块数：{est['pending_chunks']}")
        print(f"  预估 LLM 调用数：{est['llm_calls']}")
        print(f"  预估 Token 数：{est['estimated_tokens']:,}")
        print("  注意：实际调用前请确认 LLM 费用预算。")
        return

    print(f"=== 批量运行开始 skip_existing={skip_existing} ===")
    report = run_batch(
        db_path,
        standards=stds,
        skip_existing=skip_existing,
        limit_per_std=args.limit_per_std,
    )
    print(f"  处理标准数：{report.standards_processed}")
    print(f"  总待处理块：{report.total_pending_chunks}")
    print(f"  已处理块：{report.processed_chunks}")

    out_ttl = Path(args.output)
    from .pipeline import export_approved
    exported = export_approved(db_path, out_ttl)
    print(f"  导出三元组：{exported} → {out_ttl}")

    from .metrics import (
        collect_gate_metrics,
        collect_kb_metrics,
        collect_stage_metrics,
        export_sample_for_review,
        render_report,
    )
    stage = collect_stage_metrics(db_path)
    gate = collect_gate_metrics(db_path)
    kb = collect_kb_metrics(out_ttl, Path("schema"))
    text = render_report(stage, gate, kb)

    report_path = Path(
        args.report or f"outputs/batch_run_report_{datetime.now().strftime('%Y%m%d')}.md"
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(text, encoding="utf-8")
    print(f"  报告写入：{report_path}")

    if args.sample > 0:
        sample_path = report_path.with_suffix("").parent / "expert_sample.csv"
        n = export_sample_for_review(db_path, args.sample, sample_path)
        print(f"  专家抽样 CSV：{n} 条 → {sample_path}")


if __name__ == "__main__":
    _main()
