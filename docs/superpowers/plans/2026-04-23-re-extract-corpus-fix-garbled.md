# 重新提取语料库（修复中文乱码） Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 重新提取 P1 级标准文档语料，修复由于 PDF 文本层损坏导致的中文乱码问题，并生成新的 `doc_index_new.db`。

**Architecture:** 
1. 安装并启用 `paddleocr` 作为 fallback。
2. 针对已知存在乱码且无法自动触发 OCR 的文档（如 GB1094.1-2013）强制执行 OCR。
3. 修改 `build_corpus.py` 默认输出路径或使用环境变量，执行全量重提。

**Tech Stack:** Python, paddleocr, pdfplumber, sqlite3

---

### Task 1: 增强 OCR 触发机制

**Files:**
- Modify: `src/pipeline/corpus_builder.py`

- [ ] **Step 1: 添加强制 OCR 列表并修改触发逻辑**

在 `src/pipeline/corpus_builder.py` 中添加 `_FORCE_OCR_IDS`，并在 `extract_chunks_pdf` 中结合该列表与 `_is_text_unusable` 进行判定。

```python
# 明确已知文本层损坏或部分乱码的文档 ID
_FORCE_OCR_IDS = {"GB1094-1-2013"}

def extract_chunks_pdf(doc: DocRecord) -> list[ChunkRecord]:
    # ... (前部代码保持不变) ...
    full_text = "\n".join(pages_text)

    # 逻辑变更：如果触发了 unusable 检查，或者在强制列表中，则启动 OCR
    if _is_text_unusable(full_text, page_count) or doc.standard_id in _FORCE_OCR_IDS:
        if PaddleOCR is not None:
            print(f"    → 启动 OCR 提取（原因：{'强制' if doc.standard_id in _FORCE_OCR_IDS else '文本层质量低'}，ID: {doc.standard_id}）")
            # ... (后续 OCR 逻辑) ...
```

- [ ] **Step 2: 验证 OCR 模块加载**

确保 `PaddleOCR` 在环境可用。

### Task 2: 执行重新提取

**Files:**
- Modify: `src/pipeline/build_corpus.py` (可选，或通过环境变量)

- [ ] **Step 1: 修改输出数据库路径**

虽然可以通过环境变量 `EVIDENCE_DB_PATH` 指定，但为了方便，可以临时修改 `src/pipeline/build_corpus.py` 的默认值。

```python
def main() -> None:
    # 修改默认路径为 doc_index_new.db
    db_path = Path(os.getenv("EVIDENCE_DB_PATH", "data/evidence/doc_index_new.db"))
    # ...
```

- [ ] **Step 2: 运行构建程序**

执行命令：
```bash
python src/pipeline/build_corpus.py
```
预期：
- 4 个扫描件（GB-T6451-2015 等）由于无文本层会触发 OCR。
- GB1094-1-2013 由于在强制列表中会触发 OCR。

### Task 3: 验证结果

- [ ] **Step 1: 检查新数据库内容**

查询 `doc_index_new.db` 中的 `section_path` 和 `fragment_text` 是否仍有乱码。

```bash
python -c "import sqlite3; conn = sqlite3.connect('data/evidence/doc_index_new.db'); curr = conn.cursor(); curr.execute('SELECT section_path, fragment_text FROM evidence_index LIMIT 10'); [print(f'Path: {row[0]}\nText: {row[1][:100]}...\n') for row in curr.fetchall()]; conn.close()"
```

- [ ] **Step 2: 提交代码变更（不含数据库文件）**

```bash
git add src/pipeline/corpus_builder.py src/pipeline/build_corpus.py
git commit -m "fix: force OCR for GB1094.1 to avoid garbled text and update default db path"
```
