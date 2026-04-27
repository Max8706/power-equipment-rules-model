# Step 1.3.2 知识库版本控制方案规范

## 概述

`kb_versioner` 模块为知识底座提供**快照式版本管理**：每次发布时导出已审核三元组为 TTL 快照，记录版本元数据，并支持跨版本语义 diff（新增/删除三元组数、受影响 subject 列表）。

---

## 版本 tag 格式

```
kb-v<major>.<minor>.<patch>
```

示例：`kb-v1.0.0`、`kb-v1.1.0`、`kb-v2.0.0`

- major：不兼容的知识结构变更（如本体 Schema 重大修改）
- minor：向后兼容的新增知识
- patch：错误修正或少量三元组调整

---

## 数据模型

### SQLite 表：`kb_versions`

```sql
CREATE TABLE IF NOT EXISTS kb_versions (
    version_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    tag          TEXT NOT NULL UNIQUE,
    ttl_path     TEXT NOT NULL,
    triple_count INTEGER NOT NULL DEFAULT 0,
    created_at   TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

### 数据类

```python
@dataclass(frozen=True)
class KbVersion:
    version_id: int
    tag: str            # 版本标签，如 "kb-v1.0.0"
    ttl_path: str       # TTL 快照文件绝对路径
    triple_count: int   # 快照中的三元组总数
    created_at: str     # CURRENT_TIMESTAMP（ISO 8601）

@dataclass(frozen=True)
class KbChangeSummary:
    from_tag: str
    to_tag: str
    added: int                    # to 中有、from 中无的三元组数
    removed: int                  # from 中有、to 中无的三元组数
    modified_subjects: list[str]  # 同时出现在 added/removed 集合中的 subject URI
```

---

## 公共接口

### `create_version(db_path, ttl_dir, tag, create_git_tag=False) -> KbVersion`

发布一个知识库版本：
1. 检查 `tag` 唯一性（已存在则抛 `ValueError`，**不覆盖已有快照**）
2. 调用 `export_approved_ttl` 导出已审核三元组到 `ttl_dir/{tag}.ttl`
3. 用 rdflib 统计三元组数
4. 写入 `kb_versions` 表
5. 可选：创建 git annotated tag（`create_git_tag=True`）

```python
from src.pipeline.kb_versioner import create_version
from pathlib import Path

v = create_version(
    db_path=Path("data/evidence/doc_index.db"),
    ttl_dir=Path("outputs/kb-snapshots"),
    tag="kb-v1.0.0",
    create_git_tag=True,   # 可选，默认 False
)
print(v.triple_count)  # e.g. 1523
```

### `diff_versions(ttl_path_a, ttl_path_b) -> KbChangeSummary`

纯函数：对比两个 TTL 快照，返回语义变更摘要。

- 使用 rdflib Graph set 操作，与 prefix 顺序/格式无关
- `modified_subjects`：subject 同时出现在 added 和 removed 集合中（说明该 subject 的某个属性值发生变化）
- from_tag / to_tag 取自文件名（不含 `.ttl` 后缀）

```python
from src.pipeline.kb_versioner import diff_versions

summary = diff_versions(
    Path("outputs/kb-snapshots/kb-v1.0.0.ttl"),
    Path("outputs/kb-snapshots/kb-v1.1.0.ttl"),
)
print(f"新增 {summary.added} 条，删除 {summary.removed} 条")
print(f"变更 subject: {summary.modified_subjects}")
```

### `list_versions(db_path) -> list[KbVersion]`

返回所有版本记录，按 `version_id` 升序排列。空库返回 `[]`。

---

## 设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 版本元数据存储 | SQLite 新表 | 与项目其余模块一致，可查询 |
| TTL 快照存储 | 文件系统（`ttl_dir/{tag}.ttl`） | 便于 git 管控，diff 可视 |
| TTL diff 方案 | rdflib Graph set 操作 | 语义 diff，与 prefix 格式无关 |
| Git tag 创建 | 可选（默认 False） | 测试无需 mock；CI 按需开启 |
| 唯一性检查顺序 | 先查 DB，再写文件 | 避免重复 tag 时覆盖已有快照 |
| `diff_versions` 接口 | 纯函数（两 Path → 摘要） | 独立可测，不绑定版本 ID |

---

## 与 Step 1.3.1 的关系

| 模块 | 职责 |
|------|------|
| `evidence_binder.export_approved_ttl` | 导出当前已审核三元组为合并 TTL |
| `kb_versioner.create_version` | 调用上述函数 → 快照 + 元数据 + 可选 git tag |
| `kb_versioner.diff_versions` | 对比两个版本的 TTL 文件，生成变更摘要 |

---

## 验收指标

| 指标 | 结果 |
|------|------|
| 测试数 | 11 |
| 测试覆盖率 | 87% |
| 重复 tag 不覆盖快照 | 通过 |
| rdflib 语义 diff 正确 | 通过 |
| 版本历史按 ID 排序 | 通过 |
