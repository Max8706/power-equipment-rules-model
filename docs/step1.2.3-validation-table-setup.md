# Step 1.2.3 — 三 Agent 流水线实现：第一步 — 校验表初始化

## 任务目标

为三 Agent 流水线（抽取 → 校验 → 仲裁）添加数据库表支持。首先实现**校验 Agent（Validation Agent）** 的表设计与初始化逻辑。

## 任务分解

此任务拆分为多个 step：
- **step1.2.3a**（本次）：`validation_results` 表初始化 — TDD 流程实现
- **step1.2.3b**（后续）：校验 Agent Prompt + 业务逻辑
- **step1.2.3c**（后续）：仲裁 Agent 与 arbitration_results 表
- **step1.2.3d**（后续）：三 Agent 协调流水线集成测试

## 实现方案（TDD）

### RED 阶段：编写失败测试

**文件**：`src/tests/test_pipeline.py`（新建）

```python
def test_validation_results_table_exists(tmp_path):
    db = tmp_path / "test.db"
    init_db(db)
    conn = sqlite3.connect(db)
    tables = {r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'"
    )}
    conn.close()
    assert "validation_results" in tables
```

**测试运行结果**：❌ FAILED
```
AssertionError: assert 'validation_results' in {'doc_registry', 'evidence_index', 'extraction_results', 'sqlite_sequence'}
```

### GREEN 阶段：实现表定义

**文件**：`src/pipeline/init_db.py`（修改）

在 `extraction_results` 表创建之后、`conn.commit()` 之前，追加：

```python
conn.executescript("""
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
    CREATE INDEX IF NOT EXISTS idx_val_result
        ON validation_results(result_id);
    CREATE INDEX IF NOT EXISTS idx_val_arb
        ON validation_results(needs_arb, arb_decision);
""")
```

**表字段设计**：

| 字段 | 类型 | 说明 |
|-----|------|------|
| `val_id` | INTEGER PK | 校验记录ID（自增） |
| `result_id` | INTEGER NOT NULL UNIQUE | 指向 extraction_results.result_id |
| `has_evidence_uri` | INTEGER (0/1) | 是否包含 evidence URI |
| `has_confidence` | INTEGER (0/1) | 是否包含 confidence 值 |
| `needs_arb` | INTEGER (0/1) | 是否需要人工仲裁（冲突/低可信度） |
| `arb_decision` | TEXT | 仲裁决议（pending/approved/rejected/revised） |
| `arb_turtle` | TEXT | 修正后的 Turtle（若仲裁改动） |
| `validated_at` | TIMESTAMP | 校验完成时间（自动） |

**索引设计**：
- `idx_val_result`：支持按 result_id 快速查询
- `idx_val_arb`：支持筛选待仲裁与已决议的记录

**测试运行结果**：✅ PASSED
```
test_validation_results_table_exists PASSED [100%]
```

### IMPROVE 阶段：验证全套测试

**全部测试结果**：
```
pytest src/tests/ -v
============================= 58 passed in 5.01s ==============================
```

- 新建测试 1 个：✅ test_validation_results_table_exists
- 既有测试 57 个：✅ 全部通过（无回归）

## 关键设计决策

### 1. 为何需要单独的 `validation_results` 表？

**extraction_results** 是"抽取 Agent 的原始输出"（包含 result_id、chunk_uri、turtle_text、confidence）。

**validation_results** 是"校验 Agent 对抽取结果的质量判定"（包含是否缺失关键字段、是否触发仲裁等）。

两个表分离的优势：
- 解耦抽取与校验两个 Agent 的职责
- 支持重复校验（re-validate）而不修改原始抽取记录
- 便于追踪校验决策链路

### 2. 为何 `result_id` 要 UNIQUE？

**理由**：每条抽取结果最多一条校验记录。若需要重新校验，应更新既有校验记录，而非插入新记录。

**约束**：SQLite 会在插入重复 result_id 时报错，强制"一对一"约束。

### 3. `needs_arb` 与 `arb_decision` 的关系

- `needs_arb=1, arb_decision='pending'`：待人工仲裁
- `needs_arb=1, arb_decision='approved'`：人工已认可
- `needs_arb=1, arb_decision='rejected'`：人工已驳回（删除该抽取结果）
- `needs_arb=1, arb_decision='revised'`：人工修正（arb_turtle 包含修正的 Turtle）
- `needs_arb=0`：自动通过，无需仲裁

联合索引 `(needs_arb, arb_decision)` 支持高效查询"待仲裁的记录"：
```sql
SELECT * FROM validation_results 
WHERE needs_arb=1 AND arb_decision='pending'
```

## 下一步

- **step1.2.3b**：实现校验 Agent 业务逻辑
  - 校验字段完整性（evidence_uri、confidence）
  - 校验 Turtle 语法合法性
  - 判断是否需要人工仲裁
  - 写入 validation_results 表

- **step1.2.3c**：实现仲裁 Agent
  - 人机协同审核界面：从 validation_results 查询待仲裁项
  - 仲裁决议写回 arb_decision 与 arb_turtle

## 测试覆盖

| 用例 | 文件 | 状态 |
|-----|------|------|
| 表存在性检查 | test_pipeline.py::test_validation_results_table_exists | ✅ PASSED |
| 全套测试无回归 | pytest src/tests/ | ✅ 58/58 PASSED |
