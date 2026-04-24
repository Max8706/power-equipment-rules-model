# Step 1.2.1 — 语料库标准化开发过程记录

> Phase 2 第一步：将 P1 优先级标准 PDF 预处理为结构化文本块，写入 `data/evidence/doc_index.db`

**完成日期**：2026-04-21  
**状态**：✓ 完成

---

## 1. 任务目标

将 5 份 P1 标准文档（PDF）切分为语料块，写入 SQLite，作为后续 LLM 抽取 Agent 的输入语料库。

| 文档 | 标准号 | 维度 |
|------|--------|------|
| 油浸式电力变压器技术参数和要求 | GB-T6451-2015 | S,St |
| 电力变压器 第1部分 总则 | GB1094-1-2013 | S,St |
| 变压器油中溶解气体分析和判断导则 | DL-T722-2014 | R,K |
| 电力变压器运行规程 | DL572-2010 | R,K |
| 电力变压器试验导则 | JB-T501-2006 | St,R |

---

## 2. 数据库 Schema 变更

在原有 `evidence_index` 表基础上新增：

```sql
CREATE TABLE doc_registry (
    doc_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    standard_id TEXT NOT NULL UNIQUE,
    title       TEXT NOT NULL,
    file_path   TEXT NOT NULL,
    doc_type    TEXT NOT NULL,
    priority    INTEGER DEFAULT 2,
    dimension   TEXT,
    chunk_count INTEGER DEFAULT 0,
    indexed_at  TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);
ALTER TABLE evidence_index ADD COLUMN doc_id INTEGER REFERENCES doc_registry(doc_id);
```

**幂等处理**：`ALTER TABLE ADD COLUMN` 前先查 `PRAGMA table_info`，避免重复执行报错。

---

## 3. 实现文件

| 文件 | 说明 |
|------|------|
| `src/pipeline/init_db.py` | 增加 `doc_registry` 表 + `doc_id` 列 |
| `src/pipeline/corpus_builder.py` | PDF/DOCX 提取 + 章节分块 + 写库 |
| `src/pipeline/build_corpus.py` | CLI 入口，P1 文档列表 |
| `src/tests/test_corpus_builder.py` | 13 个单元测试（in-memory SQLite） |

---

## 4. 关键设计决策

### 4.1 PDF 提取库：pdfplumber 替换 PyMuPDF

**问题**：PyMuPDF (fitz) 对部分中文 PDF 产生乱码，ToUnicode CMap 解析不准确。

**方案**：改用 pdfplumber（基于 pdfminer.six），对 CJK 字体处理更准确。

```python
import pdfplumber
with pdfplumber.open(doc.file_path) as pdf:
    text = page.extract_text(x_tolerance=3, y_tolerance=3) or ""
```

### 4.2 扫描 PDF 检测与占位块

**问题**：5 份 P1 文档中，4 份为扫描图像 PDF（无文本层），无法直接提取。

**判断条件**：`total_chars < page_count * 50`（平均每页少于 50 字符）

**处理方式**：每页生成一个 `[SCANNED_PAGE]` 占位块，标注需 OCR，但正常写入 `doc_registry`，保证元数据完整。

```python
if total_chars < page_count * 50:
    # 生成占位块，标记 [SCANNED_PAGE]
```

### 4.3 章节切块正则（中文国标适配）

```python
_SECTION_RE = re.compile(
    r"(?m)^("
    r"第[一二三四五六七八九十百\d]+章"
    r"|第[一二三四五六七八九十百\d]+节"
    r"|\d+\.\d+\.\d+\s+\S"
    r"|\d+\.\d+\s+\S"
    r"|\d+\s+[^\d\s]"
    r")"
)
```

块大小限制：`_MIN_CHUNK = 100`，`_MAX_CHUNK = 3000`（字符数）。

---

## 5. 构建结果

```
doc_registry: 5 行
evidence_index:
  GB1094-1-2013   : 155 块（真实文本层）
  GB-T6451-2015   : 61 块（[SCANNED_PAGE] 占位）
  DL-T722-2014    : 26 块（[SCANNED_PAGE] 占位）
  DL572-2010      : 16 块（[SCANNED_PAGE] 占位）
  JB-T501-2006    : 48 块（[SCANNED_PAGE] 占位）
  合计            : 306 块
```

---

## 6. 测试结果

```
pytest src/tests/test_corpus_builder.py -v
13 passed in 0.57s
```

---

## 7. 已知限制与后续处理

- **扫描件 OCR**：4 份 P1 文档（含最关键的 DL-T722-2014 故障判断导则）需 OCR 后重新索引。OCR 处理列入 Phase 2.2 Prompt 工程特殊处理分支。
- **GB1094-1-2013**：155 块真实文本，可直接用于 LLM 抽取（结构/状态维参数）。
- **Evidence URI 格式**：`doc://<standard_id>/<section_path>`，section_path 取章节标题前 60 字符。

---

## 8. 涉及的关键代码位置

- `corpus_builder.py:102` — `extract_chunks_pdf()` 扫描 PDF 检测逻辑
- `corpus_builder.py:49` — `_split_into_sections()` 章节切块正则
- `init_db.py:47` — `PRAGMA table_info` 幂等列追加
