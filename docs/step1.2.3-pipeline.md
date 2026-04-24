# Step 1.2.3 — 三 Agent 流水线实现开发过程记录

> Phase 2 第三步：将抽取 → 校验 → 仲裁三段流水线链式实现，最终导出通过审核的三元组

**完成日期**：2026-04-23
**状态**：✓ 完成

---

## 1. 任务目标

将 Step 1.2.2 已实现的抽取 Agent 串入完整三段流水线，新增校验 Agent 和仲裁 Agent，
并通过 pipeline.py 统一编排，最终将通过审核的三元组导出到 `data/knowledge_base/extracted_triples.ttl`。

---

## 2. 实现文件

| 文件 | 操作 | 说明 |
|------|------|------|
| `src/pipeline/init_db.py` | 修改 | 新增 `validation_results` 表（8 字段 + 2 索引） |
| `src/pipeline/validate_agent.py` | 新建 | 结构检查 + 置信度阈值 + 写库 |
| `src/pipeline/arbitrate_agent.py` | 新建 | LLM 修复/拒绝 flagged 条目 |
| `src/pipeline/pipeline.py` | 新建 | 三段链式编排 + export + CLI |
| `src/tests/test_validate_agent.py` | 新建 | 6 个单元测试（无 LLM） |
| `src/tests/test_arbitrate_agent.py` | 新建 | 7 个单元测试（mock LLM） |
| `src/tests/test_pipeline.py` | 新建+更新 | 3 个集成测试 |

---

## 3. 数据库 Schema 变更

```sql
CREATE TABLE IF NOT EXISTS validation_results (
    val_id           INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id        INTEGER NOT NULL UNIQUE,
    has_evidence_uri INTEGER NOT NULL DEFAULT 0,
    has_confidence   INTEGER NOT NULL DEFAULT 0,
    needs_arb        INTEGER NOT NULL DEFAULT 0,
    arb_decision     TEXT DEFAULT 'pending',
    arb_turtle       TEXT,
    validated_at     TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 4. 关键设计决策

### 4.1 校验 Agent：纯正则，不调用 rdflib

`check_turtle_structure()` 用两个正则检查必填 bdt: 属性，避免 rdflib 解析开销：

```python
_EVIDENCE_RE = re.compile(r"bdt:evidenceURI\s+")
_CONFIDENCE_RE = re.compile(r"bdt:confidence\s+(0\.\d+|1\.0|1)\b")
```

判断逻辑：缺少 evidenceURI、缺少 confidence、或所有 confidence 值均低于 0.7 → `needs_arb=True`

### 4.2 仲裁 Agent：结构化输出 + 容错解析

LLM 输出格式：
```
DECISION: accept|reject|repair
NOTE: 一句话理由
TURTLE:
<turtle 片段>
```

`parse_arb_response()` 用正则解析，格式无效时默认 reject（防御性设计）。

### 4.3 pipeline.py：职责分离

- `run_pipeline()` 负责三段抽取/校验/仲裁
- `export_approved()` 独立函数负责最终导出（可按需单独调用）
- `exported=0` 在 PipelineSummary 中是有意设计：流水线阶段不做导出，由调用方决定何时导出

---

## 5. 测试结果

```
pytest src/tests/ -v
73 passed（含全套测试，无回归）
```

各模块：
- test_validate_agent.py：6 passed
- test_arbitrate_agent.py：7 passed（mock LLM）
- test_pipeline.py：3 passed（含集成测试）

---

## 6. 流水线使用方式

```bash
# 试点运行（只处理前 5 块，验证流水线输出）
cd D:\个人知识库\project\数字孪生规则模型-知识底座构建
.venv/Scripts/python.exe -m src.pipeline.pipeline --std GB1094-1-2013 --limit 5

# 导出通过仲裁的三元组
# 自动输出到 data/knowledge_base/extracted_triples.ttl
```

---

## 7. 已知限制

- 扫描件 PDF（4/5 P1 文档）的块被 `read_chunks()` 跳过，仅 GB1094-1-2013（155 块）可用
- `exported` 字段在 PipelineSummary 中固定为 0，实际导出数由 `export_approved()` 返回值给出
- 仲裁 Agent 依赖 LLM 响应格式，若格式偏差大则默认 reject

---

## 8. 涉及的关键代码位置

- `validate_agent.py:1` — `LOW_CONF_THRESHOLD = 0.7`（置信度阈值）
- `validate_agent.py:21` — `check_turtle_structure()` 纯正则检查逻辑
- `arbitrate_agent.py:49` — `parse_arb_response()` 容错解析
- `pipeline.py:32` — `run_pipeline()` 三段链式调用
- `pipeline.py:57` — `export_approved()` rdflib 合并导出
