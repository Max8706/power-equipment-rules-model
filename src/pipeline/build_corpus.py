"""CLI 入口：对 P1 优先级标准文档执行语料库标准化。

运行方式：
    cd D:\\个人知识库\\project\\数字孪生规则模型-知识底座构建
    python src/pipeline/build_corpus.py
"""
import os
# 禁用 OneDNN (MKLDNN) 以避免某些 CPU 上的 DLL/Filter 错误
os.environ["FLAGS_use_mkldnn"] = "0"

from pathlib import Path
from dotenv import load_dotenv
from .corpus_builder import DocRecord, build_corpus

load_dotenv()

_BASE = Path("E:/01 工作/7 文献资料/01 变电设备相关标准与规范/1-变压器")
_RAW_STD = Path(r"D:\个人知识库\RAW\standards")
_ALT_DL722 = Path(
    "E:/01 工作/1 生产服务/01 变电设备工作/12 2025年工作/"
    "13 2025年第一批新技术推广应用专家评审/发变电/10.绝缘油色谱试验机器人/"
    "4-全生命周期技术、采购、运维标准规范/2-DLT 722-2014《变压器油中溶解气体分析和判断导则》.pdf"
)


def _pick_path(*candidates: Path) -> str:
    for path in candidates:
        if path.exists():
            return str(path)
    return str(candidates[0])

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
        file_path=_pick_path(
            _ALT_DL722,
            _BASE / "04 国家标准/DL T 722-2014 变压器油中溶解气体分析和判断导则.pdf",
        ),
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
    DocRecord(
        standard_id="STD-LIST-XLSX",
        title="标准号及名称列表",
        file_path=str(_BASE / "0 标准号及名称列表/01 标准号及名称列表.xlsx"),
        doc_type="xlsx",
        priority=2,
        dimension="S",
    ),
    DocRecord(
        standard_id="DLT1540-2016",
        title="油浸式交流电抗器（变压器）运行振动测量方法",
        file_path=str(_RAW_STD / "DLT 1540-2016 油浸式交流电抗器（变压器）运行振动测量方法.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="St,R",
    ),
    DocRecord(
        standard_id="QGDW12355-4-2023",
        title="智慧变电站技术规范 第4部分：数字化远传表计",
        file_path=str(_RAW_STD / "QGDW12355_4-2023智慧变电站技术规范 第4部分：数字化远传表计.md"),
        doc_type="md",
        priority=2,
        dimension="St,K",
    ),
    DocRecord(
        standard_id="SGCC-TX-SPEC-2026",
        title="南方电网110kV~500kV交流电力变压器技术规范书（通用部分）",
        file_path=str(_RAW_STD / "南方电网110kV~500kV交流电力变压器技术规范书（通用部分）2026版V1.0.pdf"),
        doc_type="pdf",
        priority=1,
        dimension="S,St,R,K",
    ),
]


def main() -> None:
    db_path = Path(os.getenv("EVIDENCE_DB_PATH", "data/evidence/doc_index_new.db"))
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
