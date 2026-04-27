# Step 1.3.1 Evidence URI 规范文档

## 一、URI 方案定义

### 格式

```
doc://<standard_id>/<section_path>
```

| 组成部分 | 说明 | 示例 |
|---------|------|------|
| `doc://` | 固定方案前缀（Custom URI Scheme） | — |
| `standard_id` | 与 `doc_registry.standard_id` 完全一致 | `GB1094-1-2013`、`DL-T722-2014` |
| `section_path` | 章节标题或区块标识，由 `corpus_builder._make_uri` 生成 | `4.1 额定容量`、`表1`、`block-3` |

### 特殊字符处理

- `section_path` **保留**中文字符、空格，与 `evidence_index.uri` 原始存储一致
- **不做 URL 编码**（RFC 3986 在 Custom Scheme 下不强制，编码后会使 DB 精确匹配失效）
- URI 作为 Turtle 字面量使用：`bdt:evidenceURI "doc://GB1094-1-2013/4.1 额定容量"^^xsd:anyURI`

### section_path 生成规则（corpus_builder）

| 场景 | section_path 格式 |
|------|-----------------|
| 中文/数字章节标题 | 原始标题截断至 60 字符，空白折叠为单空格 |
| Markdown 标题 | `# 标题` → 标题文本，截断至 60 字符 |
| 超长章节（>3000 字）子块 | `<标题>/p1`、`<标题>/p2`... |
| 无结构标题（定长分块） | `block-1`、`block-2`... |
| 扫描页占位 | `page-1`、`page-2`... |

---

## 二、使用场景

### 2.1 抽取阶段（Prompt 要求）

LLM 抽取 Agent 被要求将 chunk URI 直接写入每个个体：

```turtle
inst:h2_attention_110kv a :DGA_H2 , owl:NamedIndividual ;
    bdt:evidenceURI "doc://DL-T722-2014/表1"^^xsd:anyURI ;
    bdt:confidence 0.95 .
```

### 2.2 校验阶段（validate_agent）

`validate_agent.check_turtle_structure` 使用正则检查 `bdt:evidenceURI` 是否**出现**（presence check）。
未出现则 `needs_arb=1`，进入人工审核队列。

### 2.3 溯源绑定（evidence_binder，本步骤新增）

`evidence_binder.audit_traceability` 进行 **resolvability check**：
验证 Turtle 中的 evidence URI 值是否在 `evidence_index` 中有对应行。

| 检查类型 | 实现位置 | 检查内容 |
|---------|---------|---------|
| Presence check | `validate_agent._EVIDENCE_RE` | 属性存在（正则） |
| Resolvability check | `evidence_binder.resolve_uri` | URI 值存在于 DB |

---

## 三、evidence_binder 模块

位置：`src/pipeline/evidence_binder.py`

### 接口

```python
parse_evidence_uris(turtle_text: str) -> list[str]
```
用 rdflib 从 Turtle 片段中提取所有去重的 `bdt:evidenceURI` 值。

```python
resolve_uri(db_path: Path, evidence_uri: str) -> dict | None
```
精确匹配查询 `evidence_index`，返回 `{uri, source_file, section_path, fragment_text}` 或 `None`。

```python
audit_traceability(db_path: Path) -> TraceabilityReport
```
扫描所有已审核通过的三元组，逐一验证 evidence URI 可解析，返回：
- `total_approved`：已批准记录数
- `resolved` / `unresolved`：URI 可/不可解析数
- `traceability_rate`：可溯源率（`resolved / len(links)`）
- `links`：`EvidenceLink` 详情列表

```python
export_approved_ttl(db_path: Path, out_path: Path) -> int
```
将所有已批准 Turtle 合并输出为单一 `.ttl` 文件：
- human repair 决策使用修复后的 turtle_text
- 统一前缀头，去除各片段重复 `@prefix`
- 输出文件可被 rdflib 直接 parse（已通过测试验证）

### 决策优先级（与 review_ui 一致）

```
human_reviews.decision (accept|repair) > arb_decision='accept' (无人工时)
human_reviews.decision = reject → 完全排除
```

---

## 四、验收指标

| 指标 | 目标 | 验证方式 |
|------|------|---------|
| 可溯源率 | 100% | `audit_traceability().traceability_rate == 1.0` |
| 导出 TTL 可解析 | 无 parse error | `rdflib.Graph().parse(approved_kb.ttl)` |
| 覆盖率 | ≥80% | `pytest --cov=src.pipeline.evidence_binder`（当前 96%） |

---

## 五、已知局限

1. **presence ≠ resolvability**：LLM 可能凭空捏造不存在的 URI；`audit_traceability` 正是为此设计。
2. **中文/空格 URI**：技术上违反 RFC 3986，但与现有 DB 存储完全兼容；迁移至 percent-encoding 需 corpus 重建，属 Phase 3 之外范围。
3. **跨标准引用**：section_path 不唯一（不同标准可有同名章节），`standard_id` 前缀保证全局唯一性。
