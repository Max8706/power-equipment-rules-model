"""校验 Agent：检查 extraction_results 中 Turtle 片段的必填属性与置信度。"""
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

LOW_CONF_THRESHOLD = 0.7

_EVIDENCE_RE = re.compile(r"bdt:evidenceURI\s+")
_CONFIDENCE_RE = re.compile(r"bdt:confidence\s+(0\.\d+|1\.0|1)\b")


@dataclass(frozen=True)
class ValidationResult:
    has_evidence_uri: bool
    has_confidence: bool
    needs_arb: bool


def check_turtle_structure(turtle_text: str) -> ValidationResult:
    """纯文本正则检查：是否含 bdt:evidenceURI 和 bdt:confidence，
    以及 confidence 是否低于阈值。不调用 rdflib（快速廉价）。
    """
    has_evidence = bool(_EVIDENCE_RE.search(turtle_text))
    conf_matches = _CONFIDENCE_RE.findall(turtle_text)
    has_conf = bool(conf_matches)
    low_conf = has_conf and all(float(v) < LOW_CONF_THRESHOLD for v in conf_matches)
    needs_arb = (not has_evidence) or (not has_conf) or low_conf
    return ValidationResult(
        has_evidence_uri=has_evidence,
        has_confidence=has_conf,
        needs_arb=needs_arb,
    )


def validate_result(db_path: Path, result_id: int, turtle_text: str) -> ValidationResult:
    """对单条 extraction_result 执行结构检查，写 validation_results，返回结果。"""
    vr = check_turtle_structure(turtle_text)
    conn = sqlite3.connect(db_path)
    try:
        conn.execute(
            """INSERT OR REPLACE INTO validation_results
               (result_id, has_evidence_uri, has_confidence, needs_arb)
               VALUES (?,?,?,?)""",
            (result_id, int(vr.has_evidence_uri), int(vr.has_confidence), int(vr.needs_arb)),
        )
        conn.commit()
    finally:
        conn.close()
    return vr


def validate_all(db_path: Path) -> dict[str, int]:
    """校验所有 is_valid=1 的 extraction_results 条目，返回统计。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT result_id, turtle_text FROM extraction_results WHERE is_valid=1"
        ).fetchall()
    finally:
        conn.close()

    total = len(rows)
    needs_arb_count = 0
    for result_id, turtle_text in rows:
        vr = validate_result(db_path, result_id, turtle_text or "")
        if vr.needs_arb:
            needs_arb_count += 1

    return {
        "total": total,
        "needs_arb": needs_arb_count,
        "clean": total - needs_arb_count,
    }
