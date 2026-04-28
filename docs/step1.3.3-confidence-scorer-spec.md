# Step 1.3.3 Confidence 评分体系规范

## 概述

`confidence_scorer` 模块为知识库三元组提供**基于来源类型的置信度评分**：根据知识来源权威性（standard/expert/data/llm_inferred）、专家验证状态（人工审核加成）和信息年龄（时间衰减），计算每条三元组的综合置信度分值。

---

## 置信度模型

### 来源类型权重

| 来源类型 | 基础分 | 说明 |
|---------|--------|------|
| `standard` | 1.0 | GB/DL/IEC 标准文献，最权威 |
| `expert` | 0.85 | 专家访谈确认 |
| `data` | 0.7 | 运行数据归纳 |
| `llm_inferred` | 0.4 | LLM 推断，未经验证 |
| 未知/缺失 | 0.4 | 默认按 llm_inferred 处理 |

### 专家验证加成

仅对 `data` 和 `llm_inferred` 类型有效（+0.15）：

```
data + expert_verified       → min(0.7 + 0.15, 0.95) = 0.85
llm_inferred + expert_verified → min(0.4 + 0.15, 0.95) = 0.55
```

`standard` 和 `expert` 来源本身已具有高权威性，人工审核不额外加分。

### 时间衰减（仅 data 类）

运行数据具有时效性，引入 10 年线性衰减（最低衰减至 50%）：

```
decay = max(0.5, 1 - age_days / 3650)
final_score = data_score * decay
```

示例：
- data, 0 天 → 0.700
- data, 1825 天（5年） → 0.700 × 0.75 ≈ 0.525
- data, 3650 天（10年）→ 0.700 × 0.50 = 0.350
- data, 10000 天（>10年）→ 0.700 × 0.50 = 0.350（衰减下限）

---

## 数据模型

```python
@dataclass(frozen=True)
class ConfidenceBreakdown:
    result_id: int
    provenance: str      # standard / expert / data / llm_inferred
    expert_verified: bool
    age_days: int        # 信息年龄（天）
    base_score: float    # 来源基础分
    final_score: float   # 综合置信度（含加成/衰减）
```

---

## 公共接口

### `compute_confidence(provenance, expert_verified=False, age_days=0) -> float`

纯函数，直接计算置信度分值，不访问 DB。

```python
from src.pipeline.confidence_scorer import compute_confidence

# 标准文献来源
assert compute_confidence("standard") == 1.0

# LLM 推断 + 专家审核
assert compute_confidence("llm_inferred", expert_verified=True) == 0.55

# 运行数据 + 时间衰减（5 年）
score = compute_confidence("data", age_days=1825)
print(f"5年运行数据置信度: {score:.3f}")  # ≈ 0.525
```

### `score_result(db_path, result_id) -> ConfidenceBreakdown`

读取单条 `extraction_results` 的上下文（provenance 从 turtle 解析，expert_verified 从 `human_reviews` 读取），返回完整评分明细。

```python
from src.pipeline.confidence_scorer import score_result

bd = score_result(Path("data/evidence/doc_index.db"), result_id=42)
print(f"来源: {bd.provenance}, 最终分: {bd.final_score:.3f}")
```

### `score_all(db_path) -> list[ConfidenceBreakdown]`

批量评分所有 `is_valid=1` 的抽取结果。

```python
from src.pipeline.confidence_scorer import score_all

scores = score_all(Path("data/evidence/doc_index.db"))
high_conf = [s for s in scores if s.final_score >= 0.8]
print(f"高置信度三元组: {len(high_conf)} / {len(scores)}")
```

---

## Provenance 解析规则

来源信息从 Turtle 文本中的 `bdt:provenance` 属性读取：

```turtle
inst:winding_deformation a owl:NamedIndividual ;
    bdt:evidenceURI "doc://DL-T-722/5.2.3"^^xsd:anyURI ;
    bdt:confidence 0.9 ;
    bdt:provenance "standard" .
```

若 Turtle 中无 `bdt:provenance`（当前系统大多数旧数据），默认为 `llm_inferred`。
多个主体各有不同 provenance 时，取权重最低（最保守）值。

---

## 设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 置信度模型 | 来源权重 + 加成 + 衰减 | 与 wiki 规范一致；与仲裁 Agent `STRENGTH` 表相同权重 |
| provenance 存储位置 | Turtle 文本属性（运行时解析）| 无需 DB schema 变更；与 rdflib 解析路径一致 |
| 多 provenance 冲突 | 取最保守值（权重最低） | 避免因解析顺序不确定性导致结果不稳定 |
| expert_verified 判定 | `human_reviews.decision IN ('accept','repair')` | 与 evidence_binder 的 approval 逻辑一致 |
| age_days 计算 | `extracted_at` UTC 差值 | SQLite `CURRENT_TIMESTAMP` 为 UTC 格式 |
| 纯函数设计 | `compute_confidence` 不访问 DB | 独立可测，复用于其他计算场景 |

---

## 与上游模块的关系

| 模块 | 职责 |
|------|------|
| `extract_agent` | 写入 `extraction_results`（含 `turtle_text`，可含 `bdt:provenance`）|
| `validate_agent` | 写入 `validation_results`（`has_confidence` 检查）|
| `evidence_binder` | 提供 `human_reviews` 决策（`expert_verified` 来源）|
| `confidence_scorer` | 综合以上数据，计算最终置信度 |
| `kb_versioner` | 使用 `score_all` 结果可筛选高置信三元组参与版本快照 |

---

## 验收指标

| 指标 | 结果 |
|------|------|
| 测试数 | 20 |
| 测试覆盖率 | 91% |
| 纯函数所有分支覆盖 | 通过（12 个纯函数测试） |
| DB 集成测试 | 通过（8 个集成测试，含时间衰减通路） |
| 多 provenance 保守策略 | 通过（取最低权重） |
