"""语料块质量过滤器测试（TDD）

测试覆盖：
1. 固定样本：真实 DLT1540 块的保留/丢弃验证
2. 自适应行为：同一块在低/高 CJK 文档中不同结果
3. LLM 回退：mock 注入测试
4. 单元测试：各原子函数
"""
import pytest
from src.pipeline.corpus_builder import ChunkRecord
from src.pipeline.chunk_filter import (
    filter_chunks,
    _cjk_count,
    _cjk_density,
    _char_entropy,
    _section_prefix,
    _is_structural,
    _is_noise,
    _compute_doc_stats,
    _passes_adaptive_score,
    _collect_section_prefixes,
    NOISE_PATTERNS,
)


# ── 辅助构造 ────────────────────────────────────────────────

def make_chunk(section_path: str, text: str, std_id: str = "TEST") -> ChunkRecord:
    return ChunkRecord(
        uri=f"doc://{std_id}/{section_path}",
        standard_id=std_id,
        section_path=section_path,
        fragment_text=text,
    )


# ── 1. 固定样本（KEEP / DROP） ───────────────────────────────

KEEP_CASES = [
    ("3.1 振动位移", "3.1 振动位移 vibration displacement 质点相对于平衡位置的位移距离，通常以μm为单位表示。"),
    ("4 符号及名称", "4符号及名称 d—振动位移（单位为μm）；X——峰值振幅；f——测量频率（Hz）。"),
    ("6.1", "6.1 电抗器选择在系统运行电压及额定频率允许偏差范围内进行测量，测量仪器精度不低于1级。"),
    ("附录A", "附录A（规范性）变压器振动测量记录表，本表用于记录现场实测数据，应填写完整。"),
]

DROP_CASES = [
    ("block-1", "880毫米×1230毫米16开本0.75印张16千字"),
    ("block-2", "1540-"),
    ("block-3", "3."),
    ("block-4", "1 范围........................................1"),
    ("block-5", "2 比特 / 4 比特"),
    ("附录A/p1", "110 为用户定义功能码。"),
    ("附录A/p1", "193 C1"),
]


def _run_fixed_sample_test(keep_cases, drop_cases):
    """把所有样本放入同一个文档，调用 filter_chunks，验证结果。"""
    keep_chunks = [make_chunk(sp, txt) for sp, txt in keep_cases]
    drop_chunks = [make_chunk(sp, txt) for sp, txt in drop_cases]
    all_chunks = keep_chunks + drop_chunks

    result_uris = {c.uri for c in filter_chunks(all_chunks)}

    for chunk in keep_chunks:
        assert chunk.uri in result_uris, f"应保留但被丢弃: {chunk.section_path!r} | {chunk.fragment_text[:40]!r}"

    for chunk in drop_chunks:
        assert chunk.uri not in result_uris, f"应丢弃但被保留: {chunk.section_path!r} | {chunk.fragment_text[:40]!r}"


def test_fixed_samples_keep_and_drop():
    _run_fixed_sample_test(KEEP_CASES, DROP_CASES)


# ── 2. 自适应行为 ────────────────────────────────────────────

def _make_doc_with_long_chunks(n=10, base_text="变压器绕组温升测量方法，按照IEC标准执行，测量结果以摄氏度为单位记录。"):
    """高 CJK 文档：全是 ~120 字的长段落。"""
    return [make_chunk(f"{i+1}.1", base_text * 3, "LONG") for i in range(n)]


def _make_doc_with_short_chunks(n=10, base_text="电抗器测量方法说明。"):
    """低 CJK 文档：全是 ~10 字的短句。"""
    return [make_chunk(f"{i+1}.1", base_text, "SHORT") for i in range(n)]


def test_adaptive_short_doc_keeps_short_definition():
    """低 CJK 文档中，15 字有效定义应被保留（cjk_floor 自动降低）。"""
    short_doc = _make_doc_with_short_chunks()
    target = make_chunk("5.1", "振动位移的单位为微米。", "SHORT")
    result = filter_chunks(short_doc + [target])
    assert target.uri in {c.uri for c in result}


def test_adaptive_long_doc_drops_short_fragment():
    """高 CJK 文档中，8 字碎片不应被保留（cjk_floor 自动升高）。"""
    long_doc = _make_doc_with_long_chunks()
    fragment = make_chunk("block-99", "数字", "LONG")  # 只有2个CJK，极短
    result = filter_chunks(long_doc + [fragment])
    assert fragment.uri not in {c.uri for c in result}


# ── 3. LLM 回退 ──────────────────────────────────────────────

def _make_ambiguous_chunk() -> ChunkRecord:
    """构造一个层3a边缘失败块：有语义但 CJK 密度略低（混有英文缩写和数字）。

    这里构造一个 CJK 数量足够（>=6）但 cjk_density 偏低的块，
    通过把它放入高 CJK 文档使 cjk_floor 升高来触发层3a失败。
    """
    # 文本包含大量英文/数字导致 cjk_density ~0.25，但 cjk_count=8（刚好>STRUCT_MIN_CJK）
    return make_chunk("block-ambig", "IEC 60076-1 clause 5.2 规定额定电压 110kV 测量。", "AMBIG")


def test_llm_fallback_yes_keeps_ambiguous_chunk():
    """层3a失败 + LLM 回答 YES → 块被保留。"""
    long_doc = _make_doc_with_long_chunks(n=15)
    ambiguous = _make_ambiguous_chunk()

    mock_llm = lambda sys, usr: "YES"
    result = filter_chunks(long_doc + [ambiguous], llm_caller=mock_llm)
    assert ambiguous.uri in {c.uri for c in result}


def test_llm_fallback_no_drops_ambiguous_chunk():
    """层3a失败 + LLM 回答 NO → 块被丢弃。"""
    long_doc = _make_doc_with_long_chunks(n=15)
    ambiguous = _make_ambiguous_chunk()

    mock_llm = lambda sys, usr: "NO"
    result = filter_chunks(long_doc + [ambiguous], llm_caller=mock_llm)
    assert ambiguous.uri not in {c.uri for c in result}


def test_no_llm_caller_skips_layer3b_no_error():
    """不传 llm_caller 时，层3b静默跳过，不抛异常。"""
    chunks = [make_chunk("block-1", "some text 一些内容", "X")]
    result = filter_chunks(chunks)  # 无 llm_caller，不应抛错
    assert isinstance(result, list)


def test_llm_fallback_case_insensitive():
    """LLM 返回小写 'yes' 也应视为保留。"""
    long_doc = _make_doc_with_long_chunks(n=15)
    ambiguous = _make_ambiguous_chunk()

    mock_llm = lambda sys, usr: "yes, this is worth indexing"
    result = filter_chunks(long_doc + [ambiguous], llm_caller=mock_llm)
    assert ambiguous.uri in {c.uri for c in result}


# ── 4. 单元测试：原子函数 ────────────────────────────────────

class TestCjkCount:
    def test_pure_chinese(self):
        assert _cjk_count("你好世界") == 4

    def test_mixed(self):
        assert _cjk_count("hello世界123") == 2

    def test_empty(self):
        assert _cjk_count("") == 0


class TestCjkDensity:
    def test_pure_chinese(self):
        assert _cjk_density("你好") == pytest.approx(1.0)

    def test_half_chinese(self):
        d = _cjk_density("你好ab")
        assert 0.4 < d < 0.6

    def test_empty(self):
        assert _cjk_density("") == 0.0


class TestCharEntropy:
    def test_single_char(self):
        assert _char_entropy("aaaa") == pytest.approx(0.0)

    def test_uniform_two_chars(self):
        e = _char_entropy("ababab")
        assert e == pytest.approx(1.0)

    def test_longer_text(self):
        assert _char_entropy("变压器振动测量方法，按照标准执行。") > 2.0

    def test_empty(self):
        assert _char_entropy("") == 0.0


class TestSectionPrefix:
    def test_simple_number(self):
        assert _section_prefix("3.1 振动位移") == "3.1"

    def test_top_level(self):
        assert _section_prefix("6 测量方法") == "6"

    def test_appendix(self):
        assert _section_prefix("附录A") is None

    def test_chinese_chapter(self):
        assert _section_prefix("第三章 测量") is None

    def test_deep_number(self):
        assert _section_prefix("6.1.2.3 子条款") == "6.1.2.3"


class TestIsStructural:
    def test_numbered_section_in_prefixes(self):
        chunk = make_chunk("6.1", "6.1 电抗器选择在系统运行电压条件下进行测量。")
        assert _is_structural(chunk, {"6", "6.1"})

    def test_numbered_section_not_in_prefixes(self):
        chunk = make_chunk("6.1", "6.1 电抗器选择在系统运行电压条件下进行测量。")
        assert not _is_structural(chunk, {"3", "3.1"})

    def test_chinese_chapter(self):
        chunk = make_chunk("第三章 测量方法", "第三章 测量方法本章规定了变压器振动测量的基本要求。")
        assert _is_structural(chunk, set())

    def test_appendix(self):
        chunk = make_chunk("附录A 记录表", "附录A 记录表本附录给出了测量记录表格式，供现场使用。")
        assert _is_structural(chunk, set())

    def test_too_few_cjk(self):
        chunk = make_chunk("6.1", "6.1 IEC Test")  # CJK < 6
        assert not _is_structural(chunk, {"6", "6.1"})


class TestIsNoise:
    def test_publishing_specs(self):
        chunk = make_chunk("block", "880毫米×1230毫米16开本0.75印张16千字")
        assert _is_noise(chunk, set())

    def test_dotted_toc(self):
        chunk = make_chunk("block", "1 范围........................................1")
        assert _is_noise(chunk, set())

    def test_ellipsis_toc(self):
        chunk = make_chunk("block", "范围…………………………………………1")
        assert _is_noise(chunk, set())

    def test_page_number_fragment(self):
        chunk = make_chunk("block", "   42   ")
        assert _is_noise(chunk, set())

    def test_bit_field(self):
        chunk = make_chunk("block", "2 比特 / 4 比特")
        assert _is_noise(chunk, set())

    def test_table_row_short_number_not_in_prefixes(self):
        chunk = make_chunk("附录A/p1", "110 为用户定义功能码。")
        assert _is_noise(chunk, {"6", "6.1"})

    def test_real_section_not_noise(self):
        chunk = make_chunk("6.1", "6.1 电抗器选择在系统运行电压及额定频率下进行。")
        assert not _is_noise(chunk, {"6", "6.1"})

    def test_normal_text_not_noise(self):
        chunk = make_chunk("3.1", "振动位移是指质点相对于平衡位置的距离，单位为微米。")
        assert not _is_noise(chunk, set())


class TestComputeDocStats:
    def test_empty(self):
        stats = _compute_doc_stats([])
        assert stats.cjk_floor >= 5
        assert stats.len_median == 0.0

    def test_mixed_chunks(self):
        chunks = [
            make_chunk(f"{i}.1", "变压器振动测量方法，按照IEC标准执行，测量结果以摄氏度为单位记录。" * 3)
            for i in range(1, 6)
        ]
        stats = _compute_doc_stats(chunks)
        assert stats.cjk_floor > 5
        assert stats.len_median > 50

    def test_all_short_chunks(self):
        chunks = [make_chunk(f"{i}.1", "测量方法。") for i in range(1, 6)]
        stats = _compute_doc_stats(chunks)
        # 全是短块，presumed_good 为空，回退到 ABS_MIN_CJK
        assert stats.cjk_floor == 5  # ABS_MIN_CJK


class TestCollectSectionPrefixes:
    def test_collects_and_adds_parent(self):
        chunks = [make_chunk("6.1 标题", "内容")]
        prefixes = _collect_section_prefixes(chunks)
        assert "6.1" in prefixes
        assert "6" in prefixes  # 父编号也应被收录

    def test_multiple_chunks(self):
        chunks = [
            make_chunk("3.1 标题", "内容"),
            make_chunk("6.2 标题", "内容"),
        ]
        prefixes = _collect_section_prefixes(chunks)
        assert {"3", "3.1", "6", "6.2"}.issubset(prefixes)

    def test_non_numeric_path_ignored(self):
        chunks = [make_chunk("附录A", "内容")]
        prefixes = _collect_section_prefixes(chunks)
        assert len(prefixes) == 0


# ── 5. 边界 / 空输入 ─────────────────────────────────────────

def test_filter_empty_list():
    assert filter_chunks([]) == []


def test_layer3a_pass_keeps_chunk():
    """不是结构块、不是噪声、但自适应评分通过（层3a）→ 保留。"""
    # 构造一个 section_path 无编号（不走层1）、文本质量好的块
    good = make_chunk(
        "block-1",
        "变压器在额定频率及额定电压下运行时，铁芯振动频率为工频的两倍。"
        "测量振动应在变压器稳定运行后进行，环境噪声应低于35分贝。",
    )
    result = filter_chunks([good])
    assert good.uri in {c.uri for c in result}


def test_is_ambiguous_returns_false_for_multi_failure():
    """failures >= 2 时 _is_ambiguous 返回 False。"""
    from src.pipeline.chunk_filter import _is_ambiguous
    chunk = make_chunk("block-x", "XXXXXXXXXXXXXXXXXXXX")
    assert not _is_ambiguous(chunk, 0)   # failures=0 (passed, not called in practice)
    assert not _is_ambiguous(chunk, 2)   # failures=2
    assert not _is_ambiguous(chunk, 3)   # failures=3


def test_filter_preserves_order():
    chunks = [
        make_chunk("3.1", "振动位移是指质点相对于平衡位置的距离，单位为微米。"),
        make_chunk("4.1", "符号定义：d为振动位移（μm），f为测量频率（Hz）。"),
        make_chunk("6.1", "电抗器选择在系统运行电压及额定频率允许偏差范围内进行测量。"),
    ]
    result = filter_chunks(chunks)
    # 顺序应与输入一致
    result_paths = [c.section_path for c in result]
    input_paths = [c.section_path for c in chunks if c in result]
    assert result_paths == [c.section_path for c in chunks if c.uri in {r.uri for r in result}]
