"""SQLite 查询层：审核队列、详情、决策写入、统计。"""
import sqlite3
from pathlib import Path
from typing import Any


def get_queue(db_path: Path, filter_mode: str = "pending") -> list[dict[str, Any]]:
    """返回审核队列列表，按 confidence 升序。

    filter_mode:
        pending — needs_arb=1 且无 human_reviews 记录
        arb0    — needs_arb=0 的 spot-check 项
        all     — 全部
    """
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        if filter_mode == "pending":
            sql = """
                SELECT er.result_id, er.chunk_uri, er.extractor, er.confidence,
                       vr.needs_arb, vr.arb_decision, hr.decision AS human_decision
                FROM extraction_results er
                JOIN validation_results vr ON vr.result_id = er.result_id
                LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
                WHERE vr.needs_arb = 1 AND hr.review_id IS NULL
                ORDER BY er.confidence ASC
            """
        elif filter_mode == "arb0":
            sql = """
                SELECT er.result_id, er.chunk_uri, er.extractor, er.confidence,
                       vr.needs_arb, vr.arb_decision, hr.decision AS human_decision
                FROM extraction_results er
                JOIN validation_results vr ON vr.result_id = er.result_id
                LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
                WHERE vr.needs_arb = 0
                ORDER BY er.confidence ASC
            """
        else:  # all
            sql = """
                SELECT er.result_id, er.chunk_uri, er.extractor, er.confidence,
                       vr.needs_arb, vr.arb_decision, hr.decision AS human_decision
                FROM extraction_results er
                JOIN validation_results vr ON vr.result_id = er.result_id
                LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
                ORDER BY er.confidence ASC
            """
        rows = conn.execute(sql).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_detail(db_path: Path, result_id: int) -> dict[str, Any] | None:
    """返回单条审核详情，含原文、Turtle、LLM 决策、人工审核状态。"""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute(
            """
            SELECT er.result_id, er.chunk_uri, er.extractor, er.turtle_text,
                   er.confidence, er.status,
                   vr.needs_arb, vr.arb_decision, vr.arb_turtle, vr.arb_note,
                   vr.has_evidence_uri, vr.has_confidence,
                   ei.fragment_text, ei.section_path, ei.source_file,
                   hr.decision AS human_decision, hr.turtle_text AS human_turtle,
                   hr.note AS human_note, hr.reviewer_id, hr.reviewed_at
            FROM extraction_results er
            JOIN validation_results vr ON vr.result_id = er.result_id
            LEFT JOIN evidence_index ei ON ei.uri = er.chunk_uri
            LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
            WHERE er.result_id = ?
            """,
            (result_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def upsert_review(
    db_path: Path,
    result_id: int,
    decision: str,
    turtle_text: str | None,
    note: str | None,
    reviewer_id: str,
) -> None:
    """插入或更新 human_reviews 记录（UPSERT）。"""
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """
            INSERT INTO human_reviews (result_id, decision, turtle_text, note, reviewer_id)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(result_id) DO UPDATE SET
                decision    = excluded.decision,
                turtle_text = excluded.turtle_text,
                note        = excluded.note,
                reviewer_id = excluded.reviewer_id,
                reviewed_at = CURRENT_TIMESTAMP
            """,
            (result_id, decision, turtle_text, note, reviewer_id),
        )
        conn.commit()
    finally:
        conn.close()


def get_stats(db_path: Path) -> dict[str, int]:
    """返回审核统计概览。"""
    conn = sqlite3.connect(db_path)
    try:
        total = conn.execute(
            "SELECT COUNT(*) FROM extraction_results er JOIN validation_results vr ON vr.result_id = er.result_id"
        ).fetchone()[0]
        reviewed = conn.execute("SELECT COUNT(*) FROM human_reviews").fetchone()[0]
        accept = conn.execute(
            "SELECT COUNT(*) FROM human_reviews WHERE decision='accept'"
        ).fetchone()[0]
        reject = conn.execute(
            "SELECT COUNT(*) FROM human_reviews WHERE decision='reject'"
        ).fetchone()[0]
        repair = conn.execute(
            "SELECT COUNT(*) FROM human_reviews WHERE decision='repair'"
        ).fetchone()[0]
        pending = conn.execute(
            """SELECT COUNT(*) FROM validation_results vr
               LEFT JOIN human_reviews hr ON hr.result_id = vr.result_id
               WHERE vr.needs_arb = 1 AND hr.review_id IS NULL"""
        ).fetchone()[0]
        return {
            "total": total,
            "reviewed": reviewed,
            "pending": pending,
            "accept": accept,
            "reject": reject,
            "repair": repair,
        }
    finally:
        conn.close()
