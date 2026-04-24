# 语料块质量过滤方案 v2

> 在 Opus v1 设计基础上的两处修改：(A) 层 1 仅用结构信号（移除内容关键词）；(B) 层 3 新增 LLM 回退兜底。

## 0. 前置问题（与 v1 相同，必须同步修改）

`corpus_builder.py` 的 splitter 内有硬编码 `len(block) >= _MIN_CHUNK`，短块在进入过滤器之前就被丢弃。

**必须同时改**：
- splitter 中的 `_MIN_CHUNK` 门改为 `_MIN_RAW_CHUNK = 10`（仅防空白/纯标点）
- 真正的语义过滤交给 `chunk_filter.py`

---

## 1. 架构（三层 + LLM 兜底）

```
候选块 ──► 层 1 结构硬接受（仅结构信号）──► 保留
              │ 未命中
              ▼
          层 2 噪声硬拒绝（8条正则 + 短行启发式）──► 丢弃
              │ 未命中
              ▼
          层 3a 自适应评分（CJK密度 + 熵 + 标点）──► 通过 → 保留
              │ 未通过 + 模糊（至少1个信号通过）
              ▼
          层 3b LLM 回退（可选注入）──► LLM 判断 YES/NO
              │ 无 LLM 注入 或 LLM=NO
              ▼
            丢弃
```

---

## 2. 各层算法

### 层 1：结构硬接受（**仅结构信号，无内容关键词**）

v2 与 v1 的唯一区别：**移除** `_STANDARD_KEYWORD_RE`（不再用"术语定义/范围/规范性引用文件"等词判断）。

保留规则（命中任一 + CJK >= STRUCT_MIN_CJK=6 即接受）：

| 规则 | 模式 | 例子 |
|------|------|------|
| 数字编号节 | `section_path` 匹配 `^\d+(\.\d+){0,3}(\s|$)` 且该编号在 `section_prefixes` 中 | `6.1 电抗器选择` |
| 中文章节 | `section_path` 匹配 `^第[一二三四五六七八九十百千0-9]+[章节部分篇]` | `第三章 测量方法` |
| 附录 | `section_path` 以 `附录` 开头 | `附录A` |

**不再依赖文本内容**——层 1 完全由 `section_path` 决定。

理由：不同标准的章节关键词差异大（有些不叫"术语定义"叫"名词解释"）；凡属正式章节，编号本身就是充分信号。

### 层 2：噪声硬拒绝（与 v1 相同）

8条正则模式 + 短数字行启发式（短文本 + 数字前缀 + 数字不在 `section_prefixes` 中）。

```python
NOISE_PATTERNS = (
    re.compile(r"\d+\s*毫米\s*[×xX*]\s*\d+\s*毫米"),
    re.compile(r"\d+\s*开本"),
    re.compile(r"\d+\.?\d*\s*印张|印张\s*\d+"),
    re.compile(r"\d+\s*千字|字数\s*\d+"),
    re.compile(r"\.{6,}"),
    re.compile(r"…{3,}"),
    re.compile(r"^\s*\d+\s*[-·/]?\s*\d*\s*$"),
    re.compile(r"^\s*\d+\s*比特(?:\s*/\s*\d+\s*比特)+\s*$"),
)
```

### 层 3a：自适应评分（与 v1 相同）

两遍扫描，文档级统计量：
- `cjk_floor = max(6, median(cjk_count of presumed_good) * 0.2)`
- `len_median = median(len of all chunks)`

拒绝条件（任一命中即拒绝）：
1. `cjk_count < cjk_floor`
2. `entropy < 2.5`
3. `cjk_density < 0.35` 且 `len(text) < len_median * 0.3`

### 层 3b：LLM 回退（**v2 新增**）

**触发条件**（层 3a 失败后，且符合以下任一）：
- 仅 1 个拒绝条件命中（另外 2 个通过）
- `cjk_count >= STRUCT_MIN_CJK` 且 `cjk_density >= 0.2`（有实质内容但统计量偏低）

**接口设计**（可注入，测试友好）：

```python
def filter_chunks(
    chunks: list[ChunkRecord],
    llm_caller: Optional[Callable[[str, str], str]] = None,
) -> list[ChunkRecord]:
```

`llm_caller(system_prompt, user_prompt) -> str`，与 `call_llm` 签名一致。

不传 `llm_caller` 时，层 3b 静默跳过（等同 v1 行为），不引入任何外部依赖。

**LLM Prompt**：

```
System:
你是电力行业技术标准的语料质量评估专家。
判断以下文本片段是否值得作为知识库条目入库。
入库标准：包含完整的技术定义、测量方法、参数要求、操作规程等专业知识。
拒绝标准：仅含页码、出版信息、目录虚线、表格碎片行、无语义的数字序列。
只回答 YES 或 NO，不需要解释。

User:
[文本片段内容]
```

**响应解析**：检查返回字符串是否以 `YES` 开头（大小写不敏感），是则保留。

---

## 3. splitter 修改点

`corpus_builder.py` 内所有 `if len(block) >= _MIN_CHUNK:` 改为 `if len(block.strip()) >= _MIN_RAW_CHUNK:`（`_MIN_RAW_CHUNK = 10`）。

共 5 处：
- `_split_markdown_into_sections`：L57, L79, L89 附近
- `_split_into_sections`：L120, L133 附近

过滤后，所有 extraction 函数返回前调用 `filter_chunks(raw_chunks)`（或 `filter_chunks(raw_chunks, llm_caller)`）。

---

## 4. 文件变动清单

| 文件 | 变动 |
|------|------|
| `src/pipeline/chunk_filter.py` | **新建**，约 180 行 |
| `src/pipeline/corpus_builder.py` | `_MIN_RAW_CHUNK=10`；5处 splitter 门替换；末尾接 `filter_chunks` |
| `src/tests/test_chunk_filter.py` | **新建**，TDD 测试（约 120 行） |
| `src/tests/test_corpus_builder.py` | 调整 `test_split_skips_tiny_blocks` 期望 |

---

## 5. 测试策略（TDD，先写测试）

### 5.1 固定样本（来自 DLT1540 真实噪声分析）

```python
KEEP_CASES = [
    ("3.1 振动位移", "3.1 振动位移 vibration displacement 质点相对于平衡位置的位移距离。"),
    ("4 符号及名称", "4符号及名称 d—振动位移（单位为μm）；X——峰值..."),
    ("6.1", "6.1 电抗器选择在系统运行电压及额定频率允许偏差范围内进行测量。"),
]
DROP_CASES = [
    ("block-1", "880毫米×1230毫米16开本0.75印张16千字"),
    ("block-2", "1540-"),
    ("block-3", "3. / ·3"),
    ("block-4", "1 范围........................................1"),
    ("block-5", "2 比特 / 4 比特"),
    ("附录A/p1", "110 为用户定义功能码。"),
    ("附录A/p1", "193 C1"),
]
```

### 5.2 自适应行为（同文档对比）

- **低 CJK 文档**：全是 20 字短句 → `cjk_floor` 低 → 15 字定义被保留
- **高 CJK 文档**：全是 200 字长段 → `cjk_floor` 高 → 8 字碎片被丢弃

### 5.3 LLM 回退 mock 测试

```python
def test_llm_fallback_used_for_ambiguous():
    # 构造一个层3a边缘失败的块（1个信号未通过）
    mock_llm = lambda s, u: "YES"
    result = filter_chunks([ambiguous_chunk], llm_caller=mock_llm)
    assert len(result) == 1

def test_llm_fallback_no_for_noise():
    mock_llm = lambda s, u: "NO"
    result = filter_chunks([ambiguous_chunk], llm_caller=mock_llm)
    assert len(result) == 0

def test_no_llm_caller_skips_layer3b():
    # 不传 llm_caller，层3b静默跳过，不报错
    result = filter_chunks([ambiguous_chunk])
    assert len(result) == 0  # 层3a失败 + 无LLM = 丢弃
```

### 5.4 单元测试

- `_cjk_count`, `_cjk_density`, `_char_entropy`, `_section_prefix`
- `_is_structural`: 正样本 (path='6.1', prefixes={'6.1','6'}) + 负样本 (CJK不足)
- `_is_noise`: 8条正则 + 表格行启发式 命中/不命中
- `_compute_doc_stats`: 空列表、全短块、混合块

### 5.5 覆盖率目标

`chunk_filter.py` ≥ 80%，重点覆盖层3a/3b的各分支。

---

## 6. 实施步骤

```
1. git worktree → feat/chunk-quality-filter
2. 写 test_chunk_filter.py（RED）
3. 实现 chunk_filter.py（GREEN）
4. 修改 corpus_builder.py（splitter门 + 接入filter）
5. 调整 test_corpus_builder.py 回归
6. pytest --cov，确认 ≥80%
7. code-reviewer agent
8. 写 docs/step1.2.3-chunk-quality-filter.md
9. 更新 README.md、log.md
10. commit：feat: 新增语料块质量过滤器（三层决策+LLM兜底）
```

---

## 7. 与 v1 对比

| 项目 | v1（Opus初版） | v2（本方案） |
|------|------------|-----------|
| 层1结构信号 | 编号+中文章节+附录+内容关键词 | 编号+中文章节+附录（**移除内容关键词**） |
| 层3 | 仅自适应评分 | 自适应评分 + **LLM回退（可选注入）** |
| LLM依赖 | 无 | 默认无，注入后使用 NVIDIA GLM-5.1 |
| 向后兼容 | - | `filter_chunks(chunks)` 无LLM时行为同v1 |
