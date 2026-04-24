"""语料块质量过滤器

三层决策：结构硬接受 → 噪声硬拒绝 → 自适应评分（+ 可选 LLM 回退）。
对外只暴露 filter_chunks(chunks, llm_caller=None)。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from statistics import median
from typing import Callable, Iterable, Optional

from .corpus_builder import ChunkRecord

# ── 常量 ────────────────────────────────────────────────────

STRUCT_MIN_CJK = 6       # 结构层：最少需要这么多 CJK 才放行
SHORT_TABLE_ROW_LEN = 24  # 噪声层：短于此长度 + 数字开头 → 表格碎片候选
ABS_MIN_CJK = 5           # 评分层：绝对下限
ABS_MIN_ENTROPY = 2.5     # 评分层：Shannon 熵下限
LOW_CJK_DENSITY = 0.35    # 评分层：CJK 密度下限（配合长度条件）

# 层 1 结构识别（仅结构信号，无内容关键词）
_SECTION_NUM_RE = re.compile(r"^(\d+(?:\.\d+){0,3})(?:\s|$)")
_CJK_SECTION_RE = re.compile(r"^第[一二三四五六七八九十百千0-9]+[章节部分篇]")
_APPENDIX_RE = re.compile(r"^附录[A-Za-z0-9]+(?:\s|$)")

# 层 2 噪声模式
NOISE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # 出版规格
    re.compile(r"\d+\s*毫米\s*[×xX*]\s*\d+\s*毫米"),
    re.compile(r"\d+\s*开本"),
    re.compile(r"\d+\.?\d*\s*印张|印张\s*\d+"),
    re.compile(r"\d+\s*千字|字数\s*\d+"),
    # 目录虚线
    re.compile(r"\.{6,}"),
    re.compile(r"…{3,}"),
    # 页码/编号碎片
    re.compile(r"^\s*\d+\s*[-·/]?\s*\d*\s*$"),
    # 表格位字段
    re.compile(r"^\s*\d+\s*比特(?:\s*/\s*\d+\s*比特)+\s*$"),
)

_LLM_SYSTEM = (
    "你是电力行业技术标准的语料质量评估专家。"
    "判断以下文本片段是否值得作为知识库条目入库。"
    "入库标准：包含完整的技术定义、测量方法、参数要求、操作规程等专业知识。"
    "拒绝标准：仅含页码、出版信息、目录虚线、表格碎片行、无语义的数字序列。"
    "只回答 YES 或 NO，不需要解释。"
)


# ── 原子信号 ─────────────────────────────────────────────────

def _cjk_count(text: str) -> int:
    return sum(1 for c in text if "一" <= c <= "鿿")


def _cjk_density(text: str) -> float:
    stripped = text.replace(" ", "").replace("\n", "").replace("\t", "")
    if not stripped:
        return 0.0
    return _cjk_count(stripped) / len(stripped)


def _char_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts = Counter(text)
    total = len(text)
    return -sum((c / total) * math.log2(c / total) for c in counts.values())


def _section_prefix(section_path: str) -> str | None:
    m = _SECTION_NUM_RE.match(section_path.strip())
    return m.group(1) if m else None


# ── 层 1：结构硬接受 ─────────────────────────────────────────

def _is_structural(chunk: ChunkRecord, section_prefixes: set[str]) -> bool:
    path = chunk.section_path.strip()
    text = chunk.fragment_text.strip()

    if _cjk_count(text) < STRUCT_MIN_CJK:
        return False

    prefix = _section_prefix(path)
    if prefix and prefix in section_prefixes:
        return True
    if _CJK_SECTION_RE.match(path):
        return True
    if _APPENDIX_RE.match(path):
        return True
    return False


# ── 层 2：噪声硬拒绝 ─────────────────────────────────────────

def _is_noise(chunk: ChunkRecord, section_prefixes: set[str]) -> bool:
    text = chunk.fragment_text.strip()

    for pat in NOISE_PATTERNS:
        if pat.search(text):
            return True

    # 短行 + 数字前缀 + 非章节编号 → 表格碎片
    # 不加 cjk_count 守卫：核心判断是"数字前缀不在 section_prefixes"
    if len(text) <= SHORT_TABLE_ROW_LEN:
        m = re.match(r"^\s*(\d+)", text)
        if m and m.group(1) not in section_prefixes:
            return True

    # 无 CJK 且无英文单词（3字母以上）
    if _cjk_count(text) == 0 and not re.search(r"[A-Za-z]{3,}", text):
        return True

    return False


# ── 层 3a：自适应评分 ────────────────────────────────────────

@dataclass(frozen=True)
class _DocStats:
    cjk_floor: int
    len_median: float


def _compute_doc_stats(chunks: Iterable[ChunkRecord]) -> _DocStats:
    chunks_list = list(chunks)
    if not chunks_list:
        return _DocStats(cjk_floor=ABS_MIN_CJK, len_median=0.0)

    presumed_good = [
        c for c in chunks_list
        if len(c.fragment_text) > 80 and _cjk_count(c.fragment_text) > 20
    ]
    if presumed_good:
        cjk_med = median(_cjk_count(c.fragment_text) for c in presumed_good)
        cjk_floor = max(ABS_MIN_CJK, int(cjk_med * 0.2))
    else:
        cjk_floor = ABS_MIN_CJK

    len_med = median(len(c.fragment_text) for c in chunks_list)
    return _DocStats(cjk_floor=cjk_floor, len_median=float(len_med))


def _passes_adaptive_score(chunk: ChunkRecord, stats: _DocStats) -> tuple[bool, int]:
    """返回 (通过?, 失败的信号数)。失败信号数用于层3b判断是否模糊。"""
    text = chunk.fragment_text.strip()
    cjk = _cjk_count(text)
    failures = 0

    if cjk < stats.cjk_floor:
        failures += 1
    if _char_entropy(text) < ABS_MIN_ENTROPY:
        failures += 1
    if _cjk_density(text) < LOW_CJK_DENSITY and len(text) < stats.len_median * 0.3:
        failures += 1

    return failures == 0, failures


def _is_ambiguous(chunk: ChunkRecord, failures: int) -> bool:
    """层3a失败，但仅1个信号失败 + CJK 有实质内容 → 模糊，值得 LLM 复判。"""
    if failures != 1:
        return False
    text = chunk.fragment_text.strip()
    return _cjk_count(text) >= STRUCT_MIN_CJK and _cjk_density(text) >= 0.2


# ── 前置：收集 section_prefixes ──────────────────────────────

def _collect_section_prefixes(chunks: Iterable[ChunkRecord]) -> set[str]:
    out: set[str] = set()
    for c in chunks:
        p = _section_prefix(c.section_path)
        if p:
            out.add(p)
            parts = p.split(".")
            for i in range(1, len(parts)):
                out.add(".".join(parts[:i]))
    return out


# ── 对外 API ─────────────────────────────────────────────────

def filter_chunks(
    chunks: list[ChunkRecord],
    llm_caller: Optional[Callable[[str, str], str]] = None,
) -> list[ChunkRecord]:
    """文档级两遍过滤，三层决策 + 可选 LLM 回退。

    llm_caller(system, user) -> str：与 call_llm 签名一致，不传则跳过层3b。
    """
    if not chunks:
        return []

    section_prefixes = _collect_section_prefixes(chunks)
    stats = _compute_doc_stats(chunks)

    kept: list[ChunkRecord] = []
    for chunk in chunks:
        if _is_structural(chunk, section_prefixes):
            kept.append(chunk)
            continue
        if _is_noise(chunk, section_prefixes):
            continue
        passed, failures = _passes_adaptive_score(chunk, stats)
        if passed:
            kept.append(chunk)
            continue
        if llm_caller is not None and _is_ambiguous(chunk, failures):
            response = llm_caller(_LLM_SYSTEM, chunk.fragment_text.strip())
            if response.strip().upper().startswith("YES"):
                kept.append(chunk)

    return kept
