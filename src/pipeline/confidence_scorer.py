"""Confidence 评分体系：基于来源类型、专家验证、时间衰减计算知识三元组置信度。

来源权重规范（与仲裁 Agent 一致）：
    standard     → 1.0   # GB/DL/IEC 标准文献，最权威
    expert       → 0.85  # 专家访谈确认
    data         → 0.7   # 运行数据归纳
    llm_inferred → 0.4   # LLM 推断，未经验证

主要接口：
    compute_confidence(provenance, expert_verified=False, age_days=0) -> float
    score_result(db_path, result_id) -> ConfidenceBreakdown
    score_all(db_path) -> list[ConfidenceBreakdown]
"""
import logging
import sqlite3
from dataclasses import dataclass
from pathlib import Path

_log = logging.getLogger(__name__)

_PROVENANCE_BASE: dict[str, float] = {
    "standard":     1.0,
    "expert":       0.85,
    "data":         0.7,
    "llm_inferred": 0.4,
}

_BDT_PROVENANCE = "https://dtwin.local/ns/base#provenance"


@dataclass(frozen=True)
class ConfidenceBreakdown:
    result_id: int
    provenance: str      # standard / expert / data / llm_inferred
    expert_verified: bool
    age_days: int        # 信息年龄（天），用于 data 类的时间衰减
    base_score: float    # 来源基础分
    final_score: float   # 综合置信度（含加成/衰减）


# ---------------------------------------------------------------------------
# compute_confidence — 纯函数，直接对应 wiki spec
# ---------------------------------------------------------------------------

def compute_confidence(
    provenance: str,
    expert_verified: bool = False,
    age_days: int = 0,
) -> float:
    """计算单条三元组的置信度分值。

    Args:
        provenance:      来源类型（standard/expert/data/llm_inferred）
        expert_verified: 是否经过专家审核确认（对 data/llm_inferred 有加成效果）
        age_days:        信息年龄（天），用于 data 类运行数据的时间衰减

    Returns:
        置信度分值，范围 [0.0, 1.0]
    """
    score = _PROVENANCE_BASE.get(provenance, 0.4)

    if expert_verified and provenance in ("data", "llm_inferred"):
        # cap at 0.95 to reserve 1.0 for 'standard'; unreachable with current
        # weights (max post-boost = data+expert = 0.85) but kept as a guard
        score = min(score + 0.15, 0.95)

    if provenance == "data" and age_days > 0:
        decay = max(0.5, 1 - age_days / 3650)
        score *= decay

    return round(score, 3)


# ---------------------------------------------------------------------------
# score_result — 单条结果的 DB 集成评分
# ---------------------------------------------------------------------------

def score_result(db_path: Path, result_id: int) -> ConfidenceBreakdown:
    """读取 DB 中单条抽取结果的上下文，计算综合置信度。

    Raises:
        ValueError: result_id 不存在
    """
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            """
            SELECT er.turtle_text, er.extracted_at, hr.decision
            FROM extraction_results er
            LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
            WHERE er.result_id = ?
            """,
            (result_id,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        raise ValueError(f"result_id {result_id} not found")

    turtle_text, extracted_at, human_decision = row
    provenance = _parse_provenance(turtle_text or "")
    expert_verified = human_decision in ("accept", "repair")
    age_days = _compute_age_days(extracted_at)
    base = _PROVENANCE_BASE.get(provenance, 0.4)
    final = compute_confidence(provenance, expert_verified, age_days)

    return ConfidenceBreakdown(
        result_id=result_id,
        provenance=provenance,
        expert_verified=expert_verified,
        age_days=age_days,
        base_score=base,
        final_score=final,
    )


# ---------------------------------------------------------------------------
# score_all — 批量评分
# ---------------------------------------------------------------------------

def score_all(db_path: Path) -> list[ConfidenceBreakdown]:
    """批量计算所有 is_valid=1 抽取结果的综合置信度。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT er.result_id, er.turtle_text, er.extracted_at, hr.decision
            FROM extraction_results er
            LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
            WHERE er.is_valid = 1
            """,
        ).fetchall()
    finally:
        conn.close()

    results = []
    for result_id, turtle_text, extracted_at, human_decision in rows:
        provenance = _parse_provenance(turtle_text or "")
        expert_verified = human_decision in ("accept", "repair")
        age_days = _compute_age_days(extracted_at)
        base = _PROVENANCE_BASE.get(provenance, 0.4)
        final = compute_confidence(provenance, expert_verified, age_days)
        results.append(ConfidenceBreakdown(
            result_id=result_id,
            provenance=provenance,
            expert_verified=expert_verified,
            age_days=age_days,
            base_score=base,
            final_score=final,
        ))
    return results


# ---------------------------------------------------------------------------
# private helpers
# ---------------------------------------------------------------------------

def _parse_provenance(turtle_text: str) -> str:
    """从 Turtle 片段中提取 bdt:provenance 值，默认返回 'llm_inferred'。

    多个主体各有不同 provenance 时，取权重最低值（最保守策略）。
    """
    if not turtle_text.strip():
        return "llm_inferred"
    try:
        from rdflib import Graph, URIRef
        g = Graph()
        g.parse(data=turtle_text, format="turtle")
        pred = URIRef(_BDT_PROVENANCE)
        values = [
            str(obj)
            for _, _, obj in g.triples((None, pred, None))
            if str(obj) in _PROVENANCE_BASE
        ]
        if values:
            return min(values, key=lambda v: _PROVENANCE_BASE[v])
    except Exception as exc:
        _log.warning("_parse_provenance failed: %s", exc)
    return "llm_inferred"


def _compute_age_days(extracted_at: str | None) -> int:
    """从 SQLite CURRENT_TIMESTAMP 字符串计算信息年龄（天）。"""
    if not extracted_at:
        return 0
    try:
        from datetime import datetime, timezone
        dt = datetime.fromisoformat(extracted_at)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(tz=timezone.utc)
        return max(0, (now - dt).days)
    except Exception as exc:
        _log.warning("_compute_age_days failed: %s", exc)
        return 0
