"""知识库版本控制：创建版本快照、语义 diff、版本历史查询。

版本 tag 格式建议：kb-v<major>.<minor>.<patch>，如 kb-v1.0.0

主要接口：
    create_version(db_path, ttl_dir, tag, create_git_tag=False) -> KbVersion
    diff_versions(ttl_path_a, ttl_path_b) -> KbChangeSummary
    list_versions(db_path) -> list[KbVersion]
"""
import logging
import sqlite3
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

_log = logging.getLogger(__name__)


@dataclass(frozen=True)
class KbVersion:
    version_id: int
    tag: str
    ttl_path: str
    triple_count: int
    created_at: str     # ISO 8601 字符串（来自 SQLite CURRENT_TIMESTAMP）


@dataclass(frozen=True)
class KbChangeSummary:
    from_tag: str
    to_tag: str
    added: int                         # to 中有、from 中无的三元组数
    removed: int                       # from 中有、to 中无的三元组数
    modified_subjects: list[str] = field(default_factory=list)  # 同时在 added/removed 中的 subject


# ---------------------------------------------------------------------------
# create_version
# ---------------------------------------------------------------------------

def create_version(
    db_path: Path,
    ttl_dir: Path,
    tag: str,
    create_git_tag: bool = False,
) -> KbVersion:
    """导出已审核三元组为 TTL 快照，记录版本元数据到 DB，可选创建 Git tag。

    Args:
        db_path: SQLite 数据库路径
        ttl_dir: TTL 快照存放目录（不存在则自动创建）
        tag: 版本标签，如 "kb-v1.0.0"（必须唯一）
        create_git_tag: 是否在当前 git 仓库中创建同名 annotated tag

    Returns:
        KbVersion 数据类

    Raises:
        ValueError: tag 已存在
    """
    from src.pipeline.evidence_binder import export_approved_ttl

    # 先检查唯一性，避免覆盖已有快照文件
    conn = sqlite3.connect(db_path)
    try:
        if conn.execute("SELECT 1 FROM kb_versions WHERE tag=?", (tag,)).fetchone():
            raise ValueError(f"版本 tag 已存在：{tag}")
    finally:
        conn.close()

    ttl_dir.mkdir(parents=True, exist_ok=True)
    ttl_path = ttl_dir / f"{tag}.ttl"

    export_approved_ttl(db_path, ttl_path)
    triple_count = _count_triples(ttl_path)

    conn = sqlite3.connect(db_path)
    try:
        try:
            conn.execute(
                "INSERT INTO kb_versions (tag, ttl_path, triple_count) VALUES (?,?,?)",
                (tag, str(ttl_path), triple_count),
            )
            conn.commit()
        except sqlite3.IntegrityError as exc:
            raise ValueError(f"版本 tag 已存在：{tag}") from exc

        row = conn.execute(
            "SELECT version_id, created_at FROM kb_versions WHERE tag=?", (tag,)
        ).fetchone()
    finally:
        conn.close()

    version = KbVersion(
        version_id=row[0],
        tag=tag,
        ttl_path=str(ttl_path),
        triple_count=triple_count,
        created_at=row[1],
    )

    if create_git_tag:
        _create_git_tag(tag, triple_count)

    return version


# ---------------------------------------------------------------------------
# diff_versions
# ---------------------------------------------------------------------------

def diff_versions(ttl_path_a: Path, ttl_path_b: Path) -> KbChangeSummary:
    """对比两个 TTL 文件，返回语义变更摘要（纯函数，不访问 DB）。

    使用 rdflib Graph set 操作，与 prefix 顺序/格式无关。
    from_tag / to_tag 取自文件名（不含后缀）。
    """
    from rdflib import Graph

    g_a = Graph()
    g_b = Graph()
    if ttl_path_a.exists() and ttl_path_a.stat().st_size > 0:
        g_a.parse(str(ttl_path_a), format="turtle")
    if ttl_path_b.exists() and ttl_path_b.stat().st_size > 0:
        g_b.parse(str(ttl_path_b), format="turtle")

    set_a = set(g_a)
    set_b = set(g_b)

    added_triples = set_b - set_a
    removed_triples = set_a - set_b

    subjects_added = {str(s) for s, _, _ in added_triples}
    subjects_removed = {str(s) for s, _, _ in removed_triples}
    modified = sorted(subjects_added & subjects_removed)

    return KbChangeSummary(
        from_tag=ttl_path_a.stem,
        to_tag=ttl_path_b.stem,
        added=len(added_triples),
        removed=len(removed_triples),
        modified_subjects=modified,
    )


# ---------------------------------------------------------------------------
# list_versions
# ---------------------------------------------------------------------------

def list_versions(db_path: Path) -> list[KbVersion]:
    """返回所有版本记录，按 version_id 升序排列。"""
    conn = sqlite3.connect(db_path)
    try:
        rows = conn.execute(
            "SELECT version_id, tag, ttl_path, triple_count, created_at"
            " FROM kb_versions ORDER BY version_id ASC"
        ).fetchall()
    finally:
        conn.close()

    return [
        KbVersion(
            version_id=r[0],
            tag=r[1],
            ttl_path=r[2],
            triple_count=r[3],
            created_at=r[4],
        )
        for r in rows
    ]


# ---------------------------------------------------------------------------
# private helpers
# ---------------------------------------------------------------------------

def _count_triples(ttl_path: Path) -> int:
    """解析 TTL 文件，返回三元组数。空文件返回 0。"""
    from rdflib import Graph

    if not ttl_path.exists() or ttl_path.stat().st_size == 0:
        return 0
    g = Graph()
    try:
        g.parse(str(ttl_path), format="turtle")
    except Exception as exc:
        _log.warning("_count_triples 解析失败 %s: %s", ttl_path, exc)
        return 0
    return len(g)


def _create_git_tag(tag: str, triple_count: int) -> None:
    """在当前目录创建 annotated git tag（失败时仅记录警告）。"""
    message = f"kb snapshot: triple_count={triple_count}"
    result = subprocess.run(
        ["git", "tag", "-a", tag, "-m", message],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        _log.warning("git tag 创建失败 %s: %s", tag, result.stderr.strip())
    else:
        _log.info("git tag 已创建：%s", tag)
