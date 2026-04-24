# 语义质量过滤器 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将 `_split_into_sections` 和 `_split_markdown_into_sections` 中的简单字符数门槛（`_MIN_CHUNK=50`）替换为语义质量函数 `_is_chunk_meaningful()`，保留术语定义等有意义的短块，丢弃出版信息、目录虚线、表格碎片等噪声。

**Architecture:** 新增独立函数 `_is_chunk_meaningful(text) -> bool`，内部先做噪声模式匹配（快速排除出版规格、目录虚线等），再检查最少有效 CJK 字符数（>= 8）。两个分块函数中所有 `len(block) >= _MIN_CHUNK` / `len(block) < _MIN_CHUNK` 判断统一替换为该函数调用，同时删除 `_MIN_CHUNK` 常量。

**Tech Stack:** Python 3.12, re（标准库），pytest 9.x，SQLite

---

## 文件结构

| 操作 | 文件 | 改动内容 |
|------|------|---------|
| 修改 | `src/pipeline/corpus_builder.py` | 删除 `_MIN_CHUNK`，新增 `_MIN_CJK_IN_CHUNK=8`、`_NOISE_CHUNK_PATTERNS`、`_is_chunk_meaningful()`；替换 5 处过滤判断 |
| 修改 | `src/tests/test_corpus_builder.py` | 新增 `_is_chunk_meaningful` 的 6 个单元测试；更新 3 个已有测试（`>= 50` → 语义断言） |

---

## Task 1：为 `_is_chunk_meaningful` 写失败测试

**Files:**
- Modify: `src/tests/test_corpus_builder.py`

- [ ] **Step 1.1：在测试文件顶部 import 列表中增加 `_is_chunk_meaningful`**

找到文件第 10-20 行的 import 块，在 `_is_text_unusable` 下方添加一行：

```python
from src.pipeline.corpus_builder import (
    ChunkRecord,
    DocRecord,
    _make_uri,
    _is_text_unusable,
    _is_chunk_meaningful,          # ← 新增
    _split_into_sections,
    _split_markdown_into_sections,
    build_corpus,
    extract_via_markitdown,
    index_doc,
)
```

- [ ] **Step 1.2：在 `test_is_text_unusable_for_watermark_dump` 之后追加 6 个新测试**

```python
# ── _is_chunk_meaningful ────────────────────────────────────────

def test_meaningful_keeps_terminology_definition():
    """术语定义（有意义的短块）应被保留。"""
    text = "3.1 振动位移 vibration displacement 机械系统发生振动时相对于平衡位置的距离。"
    assert _is_chunk_meaningful(text) is True


def test_meaningful_keeps_symbol_list():
    """符号列表（含多个 CJK 字符）应被保留。"""
    text = "4符号及名称 d一振动位移（单位为um）；X——峰值；Xpp—峰-峰值；L—长和宽（单位为mm）。"
    assert _is_chunk_meaningful(text) is True


def test_meaningful_keeps_short_technical_clause():
    """简短技术条款（CJK 足够）应被保留。"""
    text = "6.1 电抗器选择在系统运行电压及额定频率允许偏差范围内进行测量。"
    assert _is_chunk_meaningful(text) is True


def test_meaningful_drops_print_edition_info():
    """出版规格信息应被丢弃。"""
    text = "880毫米×1230毫米16开本0.75印张16千字"
    assert _is_chunk_meaningful(text) is False


def test_meaningful_drops_toc_dotted_line():
    """目录虚线行应被丢弃。"""
    text = "1 范围........................................................1"
    assert _is_chunk_meaningful(text) is False


def test_meaningful_drops_table_bit_fragment():
    """表格位字段碎片（CJK 过少）应被丢弃。"""
    text = "2 比特"
    assert _is_chunk_meaningful(text) is False


def test_meaningful_drops_pure_code_fragment():
    """纯标准编号碎片（无 CJK）应被丢弃。"""
    text = "1540-"
    assert _is_chunk_meaningful(text) is False
```

- [ ] **Step 1.3：运行失败测试，确认 ImportError**

```
cd D:\个人知识库\project\数字孪生规则模型-知识底座构建
.venv/Scripts/python.exe -m pytest src/tests/test_corpus_builder.py -k "meaningful" -v
```

预期输出：`ImportError: cannot import name '_is_chunk_meaningful'`

---

## Task 2：实现 `_is_chunk_meaningful`

**Files:**
- Modify: `src/pipeline/corpus_builder.py`

- [ ] **Step 2.1：删除 `_MIN_CHUNK`，添加新常量和函数**

在 `corpus_builder.py` 第 11 行，将：
```python
_MIN_CHUNK = 50
```
替换为：
```python
_MIN_CJK_IN_CHUNK = 8

_NOISE_CHUNK_PATTERNS = (
    re.compile(r"\d+毫米[×xX]\d+毫米"),   # 纸张规格：880毫米×1230毫米
    re.compile(r"印张\d*|\d*印张"),        # 印刷册数
    re.compile(r"\d+千字"),               # 字数统计
    re.compile(r"\.{4,}"),               # 目录虚线：范围.....1
)


def _is_chunk_meaningful(text: str) -> bool:
    """语义质量过滤：保留有意义的短块，丢弃噪声。

    丢弃条件（任一满足）：
    1. 匹配已知噪声模式（出版规格、目录虚线等）
    2. 有效 CJK 字符数 < _MIN_CJK_IN_CHUNK
    """
    stripped = text.strip()
    if not stripped:
        return False
    for pattern in _NOISE_CHUNK_PATTERNS:
        if pattern.search(stripped):
            return False
    cjk_count = sum(1 for c in stripped if "一" <= c <= "鿿")
    return cjk_count >= _MIN_CJK_IN_CHUNK
```

- [ ] **Step 2.2：运行测试，确认 7 个新测试全部通过**

```
.venv/Scripts/python.exe -m pytest src/tests/test_corpus_builder.py -k "meaningful" -v
```

预期：`7 passed`

---

## Task 3：替换两个分块函数中的过滤判断

**Files:**
- Modify: `src/pipeline/corpus_builder.py`（5 处替换）

- [ ] **Step 3.1：替换 `_split_markdown_into_sections` 中的 3 处**

**改动 1**（无标题回退的固定块，约第 57 行）：
```python
# 改前
if len(block) >= _MIN_CHUNK:
# 改后
if _is_chunk_meaningful(block):
```

**改动 2**（正常章节，约第 79 行）：
```python
# 改前
if len(block) >= _MIN_CHUNK:
# 改后
if _is_chunk_meaningful(block):
```

**改动 3**（超长章节的子块，约第 89 行）：
```python
# 改前
if len(sub_block) >= _MIN_CHUNK:
# 改后
if _is_chunk_meaningful(sub_block):
```

- [ ] **Step 3.2：替换 `_split_into_sections` 中的 2 处**

**改动 4**（正常章节，约第 120 行）：
```python
# 改前
if len(block) < _MIN_CHUNK:
    continue
# 改后
if not _is_chunk_meaningful(block):
    continue
```

**改动 5**（超长章节的子块，约第 133 行）：
```python
# 改前
if len(sub_block) < _MIN_CHUNK:
    continue
# 改后
if not _is_chunk_meaningful(sub_block):
    continue
```

- [ ] **Step 3.3：运行全部新测试，确认通过**

```
.venv/Scripts/python.exe -m pytest src/tests/test_corpus_builder.py -k "meaningful" -v
```

预期：`7 passed`

---

## Task 4：更新 3 个已有测试的断言

**Files:**
- Modify: `src/tests/test_corpus_builder.py`（3 处断言）

原有 3 个测试检查 `>= 50`，改为检查语义行为：

- [ ] **Step 4.1：更新 `test_split_chunk_size_bounds`**

```python
def test_split_chunk_size_bounds():
    long_text = "5.1 测试章节\n" + "X" * 5000
    chunks = _split_into_sections(long_text, "TEST-001")
    for chunk in chunks:
        assert _is_chunk_meaningful(chunk.fragment_text)
        assert len(chunk.fragment_text) <= 3000
```

- [ ] **Step 4.2：更新 `test_split_no_headings_fallback`**

```python
def test_split_no_headings_fallback():
    plain = "变压器" * 100   # 纯中文，确保 CJK 足够
    chunks = _split_into_sections(plain, "TEST-001")
    assert len(chunks) >= 1
    for c in chunks:
        assert _is_chunk_meaningful(c.fragment_text)
```

- [ ] **Step 4.3：更新 `test_split_skips_tiny_blocks`，改为测试语义噪声被过滤**

```python
def test_split_skips_noise_blocks():
    # "5 范围\n" + 10字节 → 噪声（CJK不足）；"5.1 方法\n" + 200字节中文 → 保留
    text = "5 范围\n" + "X" * 10 + "\n5.1 方法\n" + "变压器绕组温升测量方法是指在额定负载下测量" * 5
    chunks = _split_into_sections(text, "TEST-001")
    # 第一个章节（"5 范围"，内容为"XXXXXXXXXX"）是噪声，应被过滤
    for c in chunks:
        assert _is_chunk_meaningful(c.fragment_text)
```

注意：同时将文件中 `test_split_skips_tiny_blocks` 的函数名改为 `test_split_skips_noise_blocks`。

- [ ] **Step 4.4：运行全量测试，确认全部通过**

```
.venv/Scripts/python.exe -m pytest src/tests/test_corpus_builder.py -v
```

预期：`25 passed`（原 18 + 新 7）

---

## Task 5：重新入库 DLT1540，验证覆盖率提升

**Files:**（无文件改动，仅运行脚本）

- [ ] **Step 5.1：从已有快照重新分块入库**

```
cd D:\个人知识库\project\数字孪生规则模型-知识底座构建
.venv/Scripts/python.exe -c "
import os; os.environ['FLAGS_use_mkldnn'] = '0'
from pathlib import Path
from dotenv import load_dotenv; load_dotenv()
from src.pipeline.corpus_builder import _split_into_sections, index_doc, DocRecord

snap = Path('data/evidence/md/DLT1540-2016.md').read_text(encoding='utf-8')
doc = DocRecord('DLT1540-2016', '油浸式交流电抗器（变压器）运行振动测量方法',
    r'D:\个人知识库\RAW\standards\DLT 1540-2016 油浸式交流电抗器（变压器）运行振动测量方法.pdf',
    'pdf', priority=1, dimension='St,R')
chunks = _split_into_sections(snap, 'DLT1540-2016')
count = index_doc(Path('data/evidence/doc_index.db'), doc, chunks)
print(f'写入 {count} 块（目标: > 28）')
"
```

预期：块数 > 28（上一轮结果），第 3.4、3.5、3.8、3.9 等原被过滤的术语定义出现在 section_path 中。

- [ ] **Step 5.2：确认噪声块已消失**

```
.venv/Scripts/python.exe -c "
import sqlite3
conn = sqlite3.connect('data/evidence/doc_index.db')
rows = conn.execute(
    \"SELECT section_path FROM evidence_index e JOIN doc_registry r ON e.doc_id=r.doc_id WHERE r.standard_id='DLT1540-2016' ORDER BY e.rowid\"
).fetchall()
for r in rows: print(' ', r[0][:60])
conn.close()
"
```

确认：`880毫米×1230毫米...`、`1540-` 不再出现；`4符号及名称`、`5.2.1`、`6.1` 等出现。

---

## Task 6：全量测试 + 步骤文档 + README/log

- [ ] **Step 6.1：运行全量测试**

```
.venv/Scripts/python.exe -m pytest src/tests/ -q
```

预期：`85+ passed`，0 failed

- [ ] **Step 6.2：创建步骤文档 `docs/step-chunk-semantic-filter.md`**

记录：问题根因（`_MIN_CHUNK` 过于机械）、设计决策（噪声模式 + CJK 计数）、关键测试用例、入库效果对比（块数、section_path 变化）。

- [ ] **Step 6.3：更新 `README.md`**

在对应里程碑下追加语义过滤器改进条目（作为 corpus 标准化的增量改进，不新增步骤编号）。

- [ ] **Step 6.4：追加 `log.md`**

```
## [2026-04-24] corpus改进 | 语义质量过滤器
- 动作：替换 _MIN_CHUNK 为 _is_chunk_meaningful()
- 产物：src/pipeline/corpus_builder.py、src/tests/test_corpus_builder.py
- 依赖 wiki：[[details/数字孪生-规则模型]]
- 下一步：Step 1.2.4 人机协同审核界面
```

---

## 验收标准

- `pytest src/tests/ -q` → 全部通过
- `_is_chunk_meaningful("6.1 电抗器选择在系统运行电压及额定频率允许偏差范围内进行测量。")` → `True`
- `_is_chunk_meaningful("880毫米×1230毫米16开本0.75印张16千字")` → `False`
- `_is_chunk_meaningful("2 比特")` → `False`
- DLT1540 重新入库后块数 > 28，section_path 中出现 `3.4`、`3.5`、`4符号及名称`、`5.2.1`、`6.1`
- `docs/step-chunk-semantic-filter.md` 存在
