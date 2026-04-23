"""CLI 入口：对 P1 优先级标准文档执行语料库标准化。

运行方式：
    cd D:\\个人知识库\\project\\数字孪生规则模型-知识底座构建
    python src/pipeline/build_corpus.py
"""
import os
from pathlib import Path

from dotenv import load_dotenv

from .corpus_builder import DocRecord, build_corpus

load_dotenv()

_BASE = Path("E:/01 工作/7 文献资料/01 变电设备相关标准与规范/1-变压器")

P1_DOCS: list[DocRecord] = [
    DocRecord(
        standard_id="GB-T6451-2015",
        title="油浸式电力变压器技术参数和要求",
        file_path=str(_BASE / "GBT 6451-2015 油浸式电力变压器技术参数和要求.pdf.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="S,St",
    ),
    DocRecord(
        standard_id="GB1094-1-2013",
        title="电力变压器 第1部分 总则",
        file_path=str(_BASE / "GB 1094.1-2013.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="S,St",
    ),
    DocRecord(
        standard_id="DL-T722-2014",
        title="变压器油中溶解气体分析和判断导则",
        file_path=str(_BASE / "04 国家标准/DL T 722-2014 变压器油中溶解气体分析和判断导则.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="R,K",
    ),
    DocRecord(
        standard_id="DL572-2010",
        title="电力变压器运行规程",
        file_path=str(_BASE / "DL 572-2010 电力变压器运行规程.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="R,K",
    ),
    DocRecord(
        standard_id="JB-T501-2006",
        title="电力变压器试验导则",
        file_path=str(_BASE / "13-JB_T 501-2006 电力变压器试验导则.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="St,R",
    ),
]


def main() -> None:
    db_path = Path(os.getenv("EVIDENCE_DB_PATH", "data/evidence/doc_index.db"))
    print(f"构建语料库 → {db_path}")
    results = build_corpus(db_path, P1_DOCS)

    print("\n=== 语料库构建结果 ===")
    total = 0
    for std_id, count in results.items():
        status = "✓" if count > 0 else "✗"
        print(f"  {status} {std_id}: {count} 块")
        total += count
    print(f"\n  合计: {total} 块写入 {db_path}")


if __name__ == "__main__":
    main()
