# Step 1.2.5（续）批量运行与指标评估 — 开发过程文档

## 目标

在三 Agent 流水线（抽取→校验→仲裁）之上新增两个模块：

1. **`batch_runner.py`**：批量编排，支持多标准循环、skip-existing 断点续跑、dry-run 成本预估
2. **`metrics.py`**：指标采集与报告生成，覆盖抽取阶段/仲裁闸门/知识库三个维度

## 新增文件

| 文件 | 行数 | 说明 |
|------|------|------|
| `src/pipeline/batch_runner.py` | ~150 | 批量运行编排 + CLI |
| `src/pipeline/metrics.py` | ~200 | 指标采集 + 报告渲染 + 专家抽样 CSV |
| `src/tests/test_batch_runner.py` | ~160 | 13 个测试（含 CRITICAL 回归测试）|
| `src/tests/test_metrics.py` | ~120 | 8 个测试 |

## 修改现有文件（最小化）

| 文件 | 改动 | 说明 |
|------|------|------|
| `src/pipeline/extract_agent.py` | +3 行 | `run_extraction` 新增 `skip_uris: Optional[set] = None` 参数 |
| `src/pipeline/pipeline.py` | +2 行 | `run_pipeline` 新增 `skip_uris` 参数并透传 |

## 核心设计决策

### skip-existing 断点续跑

批量运行时，若 LLM 调用中途失败，重启后无需重跑已完成的语料块：

- `get_pending_uris(db, std_id)` — 返回 `evidence_index` 中未在 `extraction_results` 的 URI
- `get_done_uris(db, std_id)` — 返回已完成的 URI 集合，传给 `run_extraction(skip_uris=...)`
- 默认开启（`skip_existing=True`）

**CRITICAL bug 修复**（code-reviewer 发现）：初版错误地将 `pending_uris` 传给 `skip_uris`，导致已完成的块被重复处理、待处理的块被跳过。修复：改为传 `done_uris`，并增加专项回归测试 `test_run_batch_skip_existing_correct_uris`。

### 指标维度

| 维度 | 指标 | 数据来源 |
|------|------|---------|
| 抽取阶段 | 总数/有效数/均值置信度/置信度分布 | extraction_results |
| 仲裁闸门 | 需仲裁数/LLM accept/repair/reject/通过率 | validation_results（needs_arb=1 才计入 arb 决策）|
| 知识库 | 三元组数/个体数/关系实例数/可溯源率/Schema 类数 | rdflib 解析导出 .ttl + schema/*.ttl |

### `collect_gate_metrics` 范围约束

`arb_accept/repair/reject` 仅统计 `needs_arb=1` 的行 — `needs_arb=0` 的自动通过行的 `arb_decision='accept'` 是默认值，不代表 LLM 实际仲裁。初版未加此约束，被测试捕获后修复。

### `evidence_uri_rate` 精确范围

`subjects_with_evidence = individuals & set(g.subjects(EVIDENCE_URI, None))` — 限定在 individuals 集合内，避免 schema 类节点携带 evidenceURI 时使比率超过 1.0。

### 验收目标对照

报告末尾自动生成对照表：

| 指标 | 目标 | 状态 |
|------|------|------|
| 本体概念/个体数 | ≥500 | 达成/未达成 |
| 关系实例数 | ≥1500 | 达成/未达成 |
| 可溯源率 | 100% | 达成/未达成 |
| Schema 类数 | ≥50 | 达成/未达成 |
| 构建准确率 | ≥90%（专家标注） | ⏳ pending |
| Datalog 规则数 | ≥100（Phase 3） | ⏳ pending |

后两项在本步骤标记 pending（专家标注属人工任务，Datalog 规则属 Phase 3 范围）。

## TDD 流程

```
RED   → 17 tests FAIL（ModuleNotFoundError）
GREEN → 实现 metrics.py + batch_runner.py
FIX   → 1 test 失败（gate_metrics 范围约束）→ 修复
REVIEW → code-reviewer 发现 CRITICAL skip_uris 语义反转
FIX2  → 修复 + 新增回归测试 test_run_batch_skip_existing_correct_uris
FINAL → 21 tests PASS，覆盖率 83%，全套 152 pass
```

## CLI 用法

```bash
# 预估成本（不调用 LLM）
python -m src.pipeline.batch_runner --dry-run

# 调试：每标准限制 5 块
python -m src.pipeline.batch_runner --limit-per-std 5 --report outputs/test_report.md

# 生产批量运行（先 dry-run 确认成本）
python -m src.pipeline.batch_runner --report outputs/batch_run_report_20260427.md --sample 200
```

## 验收结果

- 21 个新测试全部通过
- 新模块覆盖率 83%（batch_runner CLI 路径未覆盖，合理豁免）
- 全套 152 tests 通过，零回归
