"""批量运行指标采集与报告生成。"""
import csv
import sqlite3
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

_ACCEPTANCE_TARGETS = {
    "individuals_total": 500,
    "relations_total": 1500,
    "evidence_uri_rate": 1.0,
    "schema_class_count": 50,
}


@dataclass(frozen=True)
class StageMetrics:
    extracted_total: int
    extracted_valid: int
    extracted_invalid: int
    avg_confidence: float
    confidence_buckets: dict


@dataclass(frozen=True)
class GateMetrics:
    needs_arb_count: int
    arb_accept: int
    arb_repair: int
    arb_reject: int
    pass_rate: float


@dataclass(frozen=True)
class KbMetrics:
    triples_total: int
    individuals_total: int
    relations_total: int
    evidence_uri_rate: float
    schema_class_count: int


def collect_stage_metrics(db_path: Path) -> StageMetrics:
    conn = sqlite3.connect(db_path)
    try:
        row = conn.execute(
            "SELECT COUNT(*), SUM(is_valid), AVG(CASE WHEN is_valid=1 THEN confidence END)"
            " FROM extraction_results"
        ).fetchone()
    finally:
        conn.close()

    total = row[0] or 0
    valid = int(row[1] or 0)
    avg_conf = round(float(row[2] or 0.0), 4)

    buckets = _confidence_buckets(db_path)
    return StageMetrics(
        extracted_total=total,
        extracted_valid=valid,
        extracted_invalid=total - valid,
        avg_confidence=avg_conf,
        confidence_buckets=buckets,
    )


def _confidence_buckets(db_path: Path) -> dict:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT confidence FROM extraction_results WHERE is_valid=1"
        ).fetchall()
    finally:
        conn.close()

    buckets = {"<0.5": 0, "0.5-0.7": 0, "0.7-0.9": 0, ">=0.9": 0, ">=0.7": 0}
    for (c,) in rows:
        v = float(c or 0)
        if v < 0.5:
            buckets["<0.5"] += 1
        elif v < 0.7:
            buckets["0.5-0.7"] += 1
        elif v < 0.9:
            buckets["0.7-0.9"] += 1
            buckets[">=0.7"] += 1
        else:
            buckets[">=0.9"] += 1
            buckets[">=0.7"] += 1
    return buckets


def collect_gate_metrics(db_path: Path) -> GateMetrics:
    conn = sqlite3.connect(db_path)
    try:
        total_ext = conn.execute("SELECT COUNT(*) FROM extraction_results").fetchone()[0] or 0
        needs_arb = conn.execute(
            "SELECT COUNT(*) FROM validation_results WHERE needs_arb=1"
        ).fetchone()[0] or 0
        accept = conn.execute(
            "SELECT COUNT(*) FROM validation_results WHERE needs_arb=1 AND arb_decision='accept'"
        ).fetchone()[0] or 0
        repair = conn.execute(
            "SELECT COUNT(*) FROM validation_results WHERE needs_arb=1 AND arb_decision='repair'"
        ).fetchone()[0] or 0
        reject = conn.execute(
            "SELECT COUNT(*) FROM validation_results WHERE needs_arb=1 AND arb_decision='reject'"
        ).fetchone()[0] or 0
        auto_pass = conn.execute(
            "SELECT COUNT(*) FROM validation_results WHERE needs_arb=0"
        ).fetchone()[0] or 0
    finally:
        conn.close()

    passed = auto_pass + accept + repair
    pass_rate = round(passed / total_ext, 4) if total_ext else 0.0
    return GateMetrics(
        needs_arb_count=needs_arb,
        arb_accept=accept,
        arb_repair=repair,
        arb_reject=reject,
        pass_rate=pass_rate,
    )


def collect_kb_metrics(ttl_path: Path, schema_dir: Path) -> KbMetrics:
    if not ttl_path.exists():
        return KbMetrics(
            triples_total=0,
            individuals_total=0,
            relations_total=0,
            evidence_uri_rate=0.0,
            schema_class_count=_count_schema_classes(schema_dir),
        )

    from rdflib import Graph, RDF, OWL, URIRef

    g = Graph()
    try:
        g.parse(str(ttl_path), format="turtle")
    except Exception as e:
        warnings.warn(f"Failed to parse KB TTL {ttl_path}: {e}")
        return KbMetrics(0, 0, 0, 0.0, _count_schema_classes(schema_dir))

    from rdflib import BNode, Literal

    NAMED_INDIVIDUAL = OWL.NamedIndividual
    individuals = set(g.subjects(RDF.type, NAMED_INDIVIDUAL))
    if not individuals:
        individuals = {
            s for s, p, o in g.triples((None, RDF.type, None))
            if not isinstance(s, BNode)
        }

    EVIDENCE_URI = URIRef("https://dtwin.local/ns/base#evidenceURI")
    subjects_with_evidence = individuals & set(g.subjects(EVIDENCE_URI, None))
    evidence_rate = (
        round(len(subjects_with_evidence) / len(individuals), 4)
        if individuals else 0.0
    )

    relations = sum(
        1 for s, p, o in g
        if s in individuals and not isinstance(o, Literal) and str(p) != str(RDF.type)
    )

    return KbMetrics(
        triples_total=len(g),
        individuals_total=len(individuals),
        relations_total=relations,
        evidence_uri_rate=evidence_rate,
        schema_class_count=_count_schema_classes(schema_dir),
    )


def _count_schema_classes(schema_dir: Path) -> int:
    if not schema_dir.is_dir():
        return 0
    from rdflib import Graph, OWL, RDF
    count = 0
    for ttl_file in schema_dir.glob("*.ttl"):
        try:
            g = Graph()
            g.parse(str(ttl_file), format="turtle")
            count += sum(1 for _ in g.subjects(RDF.type, OWL.Class))
        except Exception as e:
            warnings.warn(f"Failed to parse schema TTL {ttl_file}: {e}")
    for owl_file in schema_dir.glob("*.owl"):
        try:
            g = Graph()
            g.parse(str(owl_file))
            count += sum(1 for _ in g.subjects(RDF.type, OWL.Class))
        except Exception as e:
            warnings.warn(f"Failed to parse schema OWL {owl_file}: {e}")
    return count


def render_report(
    stage: StageMetrics,
    gate: GateMetrics,
    kb: KbMetrics,
) -> str:
    lines = [
        "# 批量运行指标报告",
        "",
        "## 抽取阶段",
        "",
        f"| 指标 | 值 |",
        f"|------|-----|",
        f"| 总抽取块数 | {stage.extracted_total} |",
        f"| 有效抽取 | {stage.extracted_valid} |",
        f"| 无效抽取 | {stage.extracted_invalid} |",
        f"| 平均置信度（有效） | {stage.avg_confidence:.3f} |",
        "",
        "**置信度分布（有效抽取）：**",
        "",
        f"| 区间 | 数量 |",
        f"|------|------|",
    ]
    for bucket in ["<0.5", "0.5-0.7", "0.7-0.9", ">=0.9"]:
        lines.append(f"| {bucket} | {stage.confidence_buckets.get(bucket, 0)} |")

    lines += [
        "",
        "## 仲裁闸门",
        "",
        f"| 指标 | 值 |",
        f"|------|-----|",
        f"| 需仲裁数 | {gate.needs_arb_count} |",
        f"| LLM accept | {gate.arb_accept} |",
        f"| LLM repair | {gate.arb_repair} |",
        f"| LLM reject | {gate.arb_reject} |",
        f"| 总通过率 | {gate.pass_rate:.1%} |",
        "",
        "## 知识库",
        "",
        f"| 指标 | 值 |",
        f"|------|-----|",
        f"| 总三元组数 | {kb.triples_total} |",
        f"| 本体概念/个体数 | {kb.individuals_total} |",
        f"| 关系实例数 | {kb.relations_total} |",
        f"| 可溯源率（evidenceURI） | {kb.evidence_uri_rate:.1%} |",
        f"| Schema 类数 | {kb.schema_class_count} |",
        "",
        "## 验收目标对照",
        "",
        "| 指标 | 目标 | 实际 | 状态 |",
        "|------|------|------|------|",
    ]

    checks = [
        ("本体概念/个体数", "≥500", kb.individuals_total, kb.individuals_total >= 500),
        ("关系实例数", "≥1500", kb.relations_total, kb.relations_total >= 1500),
        ("可溯源率", "100%", f"{kb.evidence_uri_rate:.1%}", kb.evidence_uri_rate >= 1.0),
        ("Schema 类数", "≥50", kb.schema_class_count, kb.schema_class_count >= 50),
        ("构建准确率", "≥90%（专家标注）", "待人工评估", None),
        ("Datalog 规则数", "≥100（Phase 3）", "待 Phase 3", None),
    ]
    for name, target, actual, achieved in checks:
        if achieved is None:
            status = "⏳ pending"
        elif achieved:
            status = "✅ 达成"
        else:
            status = "❌ 未达成"
        lines.append(f"| {name} | {target} | {actual} | {status} |")

    return "\n".join(lines) + "\n"


def export_sample_for_review(
    db_path: Path,
    n: int,
    out_csv: Path,
) -> int:
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            """SELECT er.result_id, er.chunk_uri, er.extractor,
                      er.turtle_text, er.confidence,
                      ei.fragment_text
               FROM extraction_results er
               LEFT JOIN evidence_index ei ON ei.uri = er.chunk_uri
               WHERE er.is_valid = 1
               ORDER BY RANDOM()
               LIMIT ?""",
            (n,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return 0

    out_csv.parent.mkdir(parents=True, exist_ok=True)
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "result_id", "chunk_uri", "extractor",
                "turtle_text", "confidence", "fragment_text",
                "expert_decision", "expert_note",
            ],
        )
        writer.writeheader()
        for row in rows:
            writer.writerow({
                "result_id": row[0],
                "chunk_uri": row[1],
                "extractor": row[2],
                "turtle_text": row[3],
                "confidence": row[4],
                "fragment_text": row[5] or "",
                "expert_decision": "",
                "expert_note": "",
            })
    return len(rows)
