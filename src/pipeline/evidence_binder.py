"""证据链绑定器：解析 Turtle 中的 bdt:evidenceURI，验证是否可溯源至 evidence_index，并导出已审核三元组。

Evidence URI 格式（现行规范）：
    doc://<standard_id>/<section_path>

    - standard_id: doc_registry.standard_id，如 GB1094-1-2013
    - section_path: 章节标题或区块标识，可含中文和空格，如 "4.1 额定容量"
    - 整体作为 xsd:anyURI 字面量存入 Turtle: bdt:evidenceURI "doc://..."^^xsd:anyURI

主要接口：
    parse_evidence_uris(turtle_text) -> list[str]
    resolve_uri(db_path, evidence_uri)  -> dict | None
    audit_traceability(db_path)         -> TraceabilityReport
    export_approved_ttl(db_path, out_path) -> int
"""
import logging
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

_log = logging.getLogger(__name__)

_BDT_EVIDENCE_URI = "https://dtwin.local/ns/base#evidenceURI"


@dataclass(frozen=True)
class EvidenceLink:
    result_id: int
    evidence_uri: str
    resolved: bool


@dataclass(frozen=True)
class TraceabilityReport:
    total_approved: int      # 已批准的 extraction_results 行数
    total_links: int         # EvidenceLink 总数（一行可有多个 URI）
    resolved: int            # resolved EvidenceLink 数
    unresolved: int          # unresolved EvidenceLink 数（resolved + unresolved == total_links）
    traceability_rate: float # resolved / total_links（空时为 1.0）
    links: list = field(default_factory=list)


# ---------------------------------------------------------------------------
# parse_evidence_uris
# ---------------------------------------------------------------------------

def parse_evidence_uris(turtle_text: str) -> list[str]:
    """从 Turtle 片段中提取所有去重的 bdt:evidenceURI 值（字符串列表）。

    使用 rdflib 解析，比正则更可靠。解析失败时返回空列表。
    """
    if not turtle_text.strip():
        return []
    try:
        from rdflib import Graph, URIRef
        g = Graph()
        g.parse(data=turtle_text, format="turtle")
        pred = URIRef(_BDT_EVIDENCE_URI)
        seen: set[str] = set()
        result: list[str] = []
        for _, _, obj in g.triples((None, pred, None)):
            val = str(obj)
            if val not in seen:
                seen.add(val)
                result.append(val)
        return result
    except Exception as exc:
        _log.warning("parse_evidence_uris failed: %s", exc)
        return []


# ---------------------------------------------------------------------------
# resolve_uri
# ---------------------------------------------------------------------------

def resolve_uri(db_path: Path, evidence_uri: str) -> Optional[dict]:
    """在 evidence_index 中查找 URI；返回行 dict 或 None。"""
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT uri, source_file, section_path, fragment_text"
            " FROM evidence_index WHERE uri=?",
            (evidence_uri,),
        ).fetchone()
    finally:
        conn.close()

    if row is None:
        return None
    return {
        "uri": row[0],
        "source_file": row[1],
        "section_path": row[2],
        "fragment_text": row[3],
    }


# ---------------------------------------------------------------------------
# _get_approved_rows
# ---------------------------------------------------------------------------

def _get_approved_rows(db_path: Path) -> list[dict]:
    """返回最终被采纳的三元组行列表，每行含 result_id 和 turtle_text。

    优先级：human_reviews.decision（accept/repair）> arb_decision='accept'（无人工审核时）
    reject 决策（包括 human reject）完全排除。
    """
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """
            SELECT
                er.result_id,
                COALESCE(hr.turtle_text, er.turtle_text) AS turtle_text,
                hr.decision AS human_decision,
                vr.arb_decision
            FROM extraction_results er
            LEFT JOIN validation_results vr ON vr.result_id = er.result_id
            LEFT JOIN human_reviews hr ON hr.result_id = er.result_id
            WHERE er.is_valid = 1
            """,
        ).fetchall()
    finally:
        conn.close()

    approved = []
    for result_id, turtle_text, human_decision, arb_decision in rows:
        if human_decision is not None:
            if human_decision in ("accept", "repair"):
                approved.append({"result_id": result_id, "turtle_text": turtle_text or ""})
        elif arb_decision == "accept":
            approved.append({"result_id": result_id, "turtle_text": turtle_text or ""})
    return approved


# ---------------------------------------------------------------------------
# _load_evidence_uri_set
# ---------------------------------------------------------------------------

def _load_evidence_uri_set(db_path: Path) -> set[str]:
    """一次性加载 evidence_index 所有 URI，供批量 resolvability 判断。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute("SELECT uri FROM evidence_index").fetchall()
    finally:
        conn.close()
    return {row[0] for row in rows}


# ---------------------------------------------------------------------------
# audit_traceability
# ---------------------------------------------------------------------------

def audit_traceability(db_path: Path) -> TraceabilityReport:
    """扫描所有已审核通过的三元组，验证其 evidence URI 是否在 evidence_index 中存在。

    字段语义：
      total_approved = 已批准的 extraction_results 行数
      total_links    = EvidenceLink 数（一行可含多个 URI，每个 URI 一条 link）
      resolved / unresolved 计 EvidenceLink，满足 resolved + unresolved == total_links

    空库或无已审核条目时，traceability_rate 视为 1.0（vacuous truth）。
    """
    approved = _get_approved_rows(db_path)
    known_uris = _load_evidence_uri_set(db_path)
    links: list[EvidenceLink] = []

    for row in approved:
        uris = parse_evidence_uris(row["turtle_text"])
        if not uris:
            links.append(EvidenceLink(
                result_id=row["result_id"],
                evidence_uri="",
                resolved=False,
            ))
        else:
            for uri in uris:
                links.append(EvidenceLink(
                    result_id=row["result_id"],
                    evidence_uri=uri,
                    resolved=uri in known_uris,
                ))

    total_links = len(links)
    resolved_count = sum(1 for lk in links if lk.resolved)
    unresolved_count = total_links - resolved_count
    rate = round(resolved_count / total_links, 4) if total_links > 0 else 1.0

    return TraceabilityReport(
        total_approved=len(approved),
        total_links=total_links,
        resolved=resolved_count,
        unresolved=unresolved_count,
        traceability_rate=rate,
        links=links,
    )


# ---------------------------------------------------------------------------
# export_approved_ttl
# ---------------------------------------------------------------------------

def export_approved_ttl(db_path: Path, out_path: Path) -> int:
    """将所有审核通过的 Turtle 片段合并输出到 out_path。

    - human repair 决策使用修复后的 turtle_text
    - 输出文件可被 rdflib 整体解析（共享前缀声明）
    - 返回导出的三元组条数（approved rows 数，非 RDF triples 数）
    """
    approved = _get_approved_rows(db_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if not approved:
        out_path.write_text(
            "# approved_kb.ttl — no approved triples yet\n", encoding="utf-8"
        )
        return 0

    _NS_HEADER = """\
@prefix cim:  <https://cim.ucaiug.io/ns#> .
@prefix bdt:  <https://dtwin.local/ns/base#> .
@prefix :     <urn:substation:ontology:> .
@prefix inst: <urn:substation:instance:> .
@prefix owl:  <http://www.w3.org/2002/07/owl#> .
@prefix xsd:  <http://www.w3.org/2001/XMLSchema#> .
@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .

"""

    blocks: list[str] = [_NS_HEADER]
    for row in approved:
        turtle = row["turtle_text"].strip()
        if not turtle:
            continue
        # 去掉片段自带的 @prefix 行，统一用顶部声明
        clean_lines = [
            ln for ln in turtle.splitlines()
            if not ln.strip().startswith("@prefix")
        ]
        blocks.append("\n".join(clean_lines).strip())

    merged = "\n\n".join(blocks)
    out_path.write_text(merged, encoding="utf-8")
    return len(approved)
