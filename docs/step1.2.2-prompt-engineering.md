# Step 1.2.2 — 抽取 Agent Prompt 工程与迭代开发过程记录

> Phase 2 第二步：设计 LLM 抽取 Agent 的 Prompt 模板，实现从标准文本块中抽取 OWL 三元组

**完成日期**：2026-04-23  
**状态**：✓ 完成（Prompt 实现 + 单元测试全绿；试点抽取待执行）

---

## 1. 任务目标

针对 `evidence_index` 中的文本块，设计三类 LLM 抽取器的 Prompt 模板，输出符合四维本体 Schema 的 Turtle 片段，并写入 `extraction_results` 表。

---

## 2. 实现文件

| 文件 | 说明 |
|------|------|
| `src/pipeline/prompts.py` | 三类 Prompt 模板 + 渲染函数 + extractor 路由 |
| `src/pipeline/extract_agent.py` | 抽取 Agent：读块→LLM→validate→写库 |
| `src/pipeline/init_db.py` | 新增 `extraction_results` 表（幂等） |
| `src/tests/test_extract_agent.py` | 15 个单元测试（mock LLM） |

---

## 3. 数据库 Schema 变更

```sql
CREATE TABLE IF NOT EXISTS extraction_results (
    result_id    INTEGER PRIMARY KEY AUTOINCREMENT,
    chunk_uri    TEXT NOT NULL,
    extractor    TEXT NOT NULL,
    turtle_text  TEXT NOT NULL,
    is_valid     INTEGER DEFAULT 0,
    confidence   REAL,
    status       TEXT DEFAULT 'pending',
    extracted_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
```

---

## 4. Prompt 设计

### 4.1 三类抽取器

| 提取器 | 目标类型 | 适用文档维度 |
|--------|----------|-------------|
| `monitoring_qty` | `:MonitoringQuantity` 子类（DGA/油质/温度阈值） | S, St |
| `diagnostic` | `:DiagnosticCriterion`（三比值/Duval 判据） | R, K |
| `maintenance` | `:MaintenanceProcedure`（运维规程、处置措施） | R, K |

### 4.2 路由逻辑

```python
def select_extractor(dimension: str) -> str:
    # dimension 含 R 或 K → diagnostic
    # 含 S 或 St → monitoring_qty
    # 默认 monitoring_qty
```

### 4.3 Few-shot 示例策略

每个 system prompt 内嵌一个具体的 Turtle 输出示例，包含：
- 正确的命名空间前缀
- `bdt:evidenceURI`（强制）
- `bdt:confidence`（强制，带赋值原则说明）
- 领域特有属性（如 `:ratioCode`、`:voltageClass`）

### 4.4 关键约束（写入 system prompt）

1. 仅输出 Turtle 片段，不加说明文字或 markdown 标记
2. 必须含 `bdt:evidenceURI`（使用输入 chunk URI）
3. 禁止在 `cim:` 命名空间下新增类/属性
4. 无可抽取内容时输出空行（不输出任何三元组）
5. confidence 赋值：明确数值→0.9，推断→0.7，模糊→0.5

---

## 5. 验证机制

### 5.1 Turtle 语法验证

```python
def validate_turtle(turtle_text: str) -> tuple[bool, float]:
    from rdflib import Graph
    g = Graph()
    g.parse(data=stripped, format="turtle")   # 失败抛异常 → False
    # 正则提取所有 bdt:confidence 值并取均值
```

### 5.2 URI 注意事项

rdflib 对 `xsd:anyURI` 字面量内容不做格式校验，但 URI 字面量中**不能有空格**（如中文章节名须 URL encode 或用 slug 形式）。

示例：
- ❌ `"doc://DL-T722-2014/5 判断方法"^^xsd:anyURI`（含空格）
- ✅ `"doc://DL-T722-2014/5-panding-fangfa"^^xsd:anyURI`
- ✅ `"doc://DL-T722-2014/sec5"^^xsd:anyURI`

---

## 6. 测试结果

```
.venv/Scripts/python.exe -m pytest src/tests/test_extract_agent.py -v
15 passed in 0.76s
```

**注意**：需使用 `.venv/Scripts/python.exe` 而非系统 Python，系统 Python 未安装 rdflib。

---

## 7. 试点抽取（待执行）

目标文档：`GB1094-1-2013`（155 块真实文本，结构/状态维）

```bash
cd D:\个人知识库\project\数字孪生规则模型-知识底座构建
.venv/Scripts/python.exe -m src.pipeline.extract_agent --std GB1094-1-2013 --limit 5
```

预期观测点：
- 5 块中 ≥3 块输出有效 Turtle（`is_valid=1`）
- 所有有效块含 `bdt:evidenceURI`
- `extraction_results` 表写入 5 行

---

## 8. 已知限制

- **扫描件文档**（4/5 P1 文档）：`[SCANNED_PAGE]` 块被 `read_chunks()` 自动跳过，不调用 LLM。DL-T722-2014（故障判断导则，维3规则维）的抽取须等待 OCR 处理。
- **GB1094-1-2013** 属于维1/维2（设备结构 + 参数规范），抽取类型为 `monitoring_qty`（温升限值、阻抗电压等）。

---

## 9. 涉及的关键代码位置

- `prompts.py:1` — 三类 system prompt 模板定义
- `prompts.py:130` — `select_extractor()` 维度路由逻辑
- `extract_agent.py:59` — `validate_turtle()` rdflib 验证 + confidence 提取
- `extract_agent.py:94` — `extract_one()` 单块抽取主流程
- `init_db.py:57` — `extraction_results` 表 + 索引创建
