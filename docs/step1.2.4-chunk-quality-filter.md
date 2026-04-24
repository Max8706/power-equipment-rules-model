# Step 1.2.4 语料块质量过滤器

## 目标

替换 `corpus_builder.py` 中的硬编码 `_MIN_CHUNK=50` 长度门，实现三层语义质量过滤，使短但有意义的技术定义（如"6.1 电抗器选择…"35字）也能入库，同时过滤出版规格、目录虚线、表格碎片等噪声块。

## 背景问题

上一步发现 DLT1540 的第4、5、6章整章缺失，根因是 `_MIN_CHUNK=50` 在 splitter 层直接丢弃了这些简短但有效的条款。降阈至 50 后覆盖率从 45% 提升到 68%，但仍有噪声块混入。

## 方案（v2）

详见：`docs/plans/2026-04-24-semantic-chunk-filter-v2.md`

三层决策架构：

```
候选块 → 层1 结构硬接受（仅结构信号）→ 保留
              ↓ 未命中
         层2 噪声硬拒绝（8条正则+短行启发式）→ 丢弃
              ↓ 未命中
         层3a 自适应评分（CJK中位数×20%自适应阈值）→ 通过则保留
              ↓ 层3a失败 + 模糊（仅1信号失败）
         层3b LLM回退（可选注入，默认跳过）→ YES保留/NO丢弃
```

## 关键设计决策

| 决策 | 选择 | 理由 |
|------|------|------|
| 层1是否用内容关键词 | **否**，仅结构信号 | 各标准章节名称不统一，用"术语定义/范围"等词会漏掉"名词解释"等变体 |
| LLM接口 | injectable `llm_caller=None` | 测试不依赖外部API；生产可注入 `call_llm` |
| splitter修改 | `_MIN_CHUNK→_MIN_RAW_CHUNK=10` | 必须在splitter层放行短块，否则过滤器永远看不到 |
| 附录规则 | `^附录[A-Za-z0-9]+(?:\s|$)` | 防止"附录A/p1"子分页块被错误放行 |

## 实现过程（TDD）

### RED → GREEN

1. 先写 `test_chunk_filter.py`（43个测试），确认 ImportError 失败
2. 实现 `chunk_filter.py`，发现2个失败：
   - "110 为用户定义功能码。" 被保留：噪声层的 `cjk_count < 4` 守卫过于严格，移除
   - "附录A/p1" 被放行：`_APPENDIX_RE` 过于宽泛，改为 `^附录[A-Za-z0-9]+(?:\s|$)`
3. 修改后 43/43 绿

### 回归修复

`corpus_builder.py` 修改触发3个已有测试失败：
- `test_split_skips_tiny_blocks`：splitter 不再主动丢弃短块，测试更新为 `filter_chunks(_split_into_sections(...))`
- 2个 MarkItDown 测试：`extract_via_markitdown` 在测试环境缺少 `NVIDIA_API_KEY`，补充 `openai.OpenAI` mock

### 覆盖率

`chunk_filter.py`：100%（121 行，0 漏）

## 文件变动

| 文件 | 变动 |
|------|------|
| `src/pipeline/chunk_filter.py` | **新建**，181行 |
| `src/pipeline/corpus_builder.py` | `_MIN_RAW_CHUNK=10`；5处splitter门；3处接入`filter_chunks` |
| `src/tests/test_chunk_filter.py` | **新建**，45测试 |
| `src/tests/test_corpus_builder.py` | 3处回归调整 |

## 验收结果

- `pytest src/tests/test_chunk_filter.py src/tests/test_corpus_builder.py` → **63 passed**
- `chunk_filter.py` 覆盖率 → **100%**
- 固定样本：DLT1540 真实噪声块 7/7 被正确丢弃，4/4 正文块被保留

## 下一步

- 对现有入库标准重新运行 `build_corpus`，验证覆盖率提升
- 考虑在 CI 中启用 LLM 回退（注入 `call_llm`）以救回灰色地带块
