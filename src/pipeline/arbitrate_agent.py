"""仲裁 Agent：对 flagged 的 extraction_results 进行 LLM 修复/拒绝决策。"""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

_DECISION_RE = re.compile(r"DECISION:\s*(accept|reject|repair)", re.IGNORECASE)
_NOTE_RE = re.compile(r"NOTE:\s*(.+?)(?=\nTURTLE:|\Z)", re.DOTALL)
_TURTLE_RE = re.compile(r"TURTLE:\s*\n(.*)", re.DOTALL)

_ARB_SYSTEM = """\
你是变压器数字孪生知识底座的仲裁 Agent。

你将收到一段从标准文档中提取的 Turtle 片段（可能存在问题），以及标注的问题原因。

你的任务：判断该片段应当 accept（接受）、reject（拒绝）还是 repair（修复）。

输出格式（严格遵守，不加任何额外内容）：
DECISION: accept|reject|repair
NOTE: 一句话说明理由
TURTLE:
<如果 accept 或 repair，在此输出最终 Turtle 片段；如果 reject 则留空>

规则：
- accept：内容正确，即使置信度低或缺少某些属性，只要核心知识可信
- reject：内容无法从原文确认，或与领域知识矛盾
- repair：内容可信但缺少必填属性（如 bdt:evidenceURI），补充后 accept
- 修复后的 Turtle 必须含 bdt:evidenceURI 和 bdt:confidence"""


@dataclass(frozen=True)
class ArbitrationDecision:
    decision: str
    note: str
    final_turtle: str


def render_arb_prompt(chunk_uri: str, turtle_text: str, flag_reason: str) -> tuple[str, str]:
    user = (
        f"Chunk URI：{chunk_uri}\n"
        f"标注问题：{flag_reason}\n\n"
        f"--- Turtle 片段 ---\n{turtle_text}\n--- 结束 ---\n\n"
        "请给出仲裁决策："
    )
    return _ARB_SYSTEM, user


def parse_arb_response(response: str, original_turtle: str) -> ArbitrationDecision:
    """解析 LLM 仲裁响应，容错处理格式不规范情况。"""
    m_decision = _DECISION_RE.search(response)
    if not m_decision:
        return ArbitrationDecision(decision="reject", note="LLM 响应格式无效", final_turtle="")

    decision = m_decision.group(1).lower()
    note_m = _NOTE_RE.search(response)
    note = note_m.group(1).strip() if note_m else ""

    if decision == "reject":
        return ArbitrationDecision(decision="reject", note=note, final_turtle="")

    turtle_m = _TURTLE_RE.search(response)
    final_turtle = turtle_m.group(1).strip() if turtle_m else original_turtle
    return ArbitrationDecision(decision=decision, note=note, final_turtle=final_turtle)


def _flag_reason(has_evidence_uri: int, has_confidence: int) -> str:
    reasons = []
    if not has_evidence_uri:
        reasons.append("缺少 bdt:evidenceURI")
    if not has_confidence:
        reasons.append("缺少 bdt:confidence")
    if not reasons:
        reasons.append("置信度低于阈值")
    return "；".join(reasons)


def arbitrate_one(
    db_path: Path,
    result_id: int,
    turtle_text: str,
    chunk_uri: str,
    flag_reason: str,
    llm_caller: Optional[Callable[[str, str], str]] = None,
) -> ArbitrationDecision:
    if llm_caller is None:
        from .llm_client import call_llm as llm_caller  # type: ignore[assignment]

    system, user = render_arb_prompt(chunk_uri, turtle_text, flag_reason)
    response = llm_caller(system, user)
    decision = parse_arb_response(response, turtle_text)

    arb_turtle = decision.final_turtle if decision.decision != "reject" else None
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """UPDATE validation_results
               SET arb_decision=?, arb_turtle=?
               WHERE result_id=?""",
            (decision.decision, arb_turtle, result_id),
        )
        conn.commit()
    finally:
        conn.close()
    return decision


def arbitrate_all(
    db_path: Path,
    llm_caller: Optional[Callable[[str, str], str]] = None,
) -> dict[str, int]:
    """对所有 needs_arb=1 且 arb_decision='pending' 的条目执行仲裁，返回统计。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """SELECT vr.result_id, er.turtle_text, er.chunk_uri,
                      vr.has_evidence_uri, vr.has_confidence
               FROM validation_results vr
               JOIN extraction_results er ON vr.result_id = er.result_id
               WHERE vr.needs_arb=1 AND vr.arb_decision='pending'""",
        ).fetchall()
    finally:
        conn.close()

    counts: dict[str, int] = {"flagged": len(rows), "accepted": 0, "rejected": 0, "repaired": 0}
    for result_id, turtle_text, chunk_uri, has_ev, has_conf in rows:
        reason = _flag_reason(has_ev, has_conf)
        decision = arbitrate_one(
            db_path, result_id, turtle_text or "", chunk_uri, reason, llm_caller
        )
        key = {"accept": "accepted", "reject": "rejected", "repair": "repaired"}.get(
            decision.decision, "rejected"
        )
        counts[key] += 1

    return counts
