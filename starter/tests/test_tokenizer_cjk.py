"""Bug #6 回归测试：中文分词。

现状：`tokenize()` 只做 `text.lower().split()`，中文没有空格，整句会变成
一个词，BM25 的倒排表里永远查不到，检索分数恒为 0。`docfacts.vocab_coverage`
的注释写着「只看二元组与英文词，单个汉字在二元组索引里本来就不会出现」，
说明索引侧本来就是按二元组设计的——分词实现和索引设计对不上。

这组测试断言的是**性质**，不是某一张固定词表：
中文要被切成多个词、英文数字与门店编号要保持完整、查询与文档必须走同一套
规则。这样换实现（二元组 / 词典 / 混合）都不会误伤。

本文件不修改任何生产代码，只描述期望行为。
"""

from __future__ import annotations

from pathlib import Path

import pytest

from kbqa.chunker import chunk_documents
from kbqa.docfacts import DocFacts
from kbqa.index import load_index
from kbqa.loader import load_knowledge_base
from kbqa.retriever import Retriever
from kbqa.tokenizer import content_tokens, tokenize

#: conftest 里 session 级的 `client` 夹具会把 `Retriever.search` 整个替换成
#: 固定返回（为了让 API 测试不依赖真实知识库）。那个替换是全局的、不还原，
#: 于是任何走 search 的测试都会随用例顺序变成假实现。
#: 模块导入发生在收集阶段、早于任何夹具执行，这里先抓一份真实现下来，
#: 每次测试前装回去，保证本文件的检索断言测的是真代码。
_REAL_SEARCH = Retriever.search


@pytest.fixture(autouse=True)
def real_retriever_search():
    saved = Retriever.search
    Retriever.search = _REAL_SEARCH
    yield
    Retriever.search = saved


# ---------------------------------------------------------------- 临时小知识库

DOC_REIMBURSE = """# 差旅报销制度

制定部门：财务部
生效日期：2026-01-01

## 一、总则

1. 本制度适用于全体正式员工与实习生。
2. 所有报销必须凭合规发票，发票抬头为公司全称。

## 二、审批流程

1. 出差前填写《出差申请单》，由直属主管审批。
2. 单次差旅预算超过 5000 元的，需部门负责人二次审批。

## 三、提交时限

1. 出差结束后 10 个工作日内提交发票。
2. 逾期未提交的，本年度不再受理。
3. 流程编号 REIMB7788 仅用于核对，不作为报销凭据。

## 四、附则

本制度自生效日期起执行，由财务部负责解释。
"""

DOC_HOTEL = """# 差旅住宿标准

## 一、标准

1. 一线城市每晚不超过 500 元。
2. 其他城市每晚不超过 350 元。

## 二、超标处理

1. 超标部分由个人承担。
"""

DOC_PARTY = """# 2026 年年会通知

## 一、时间地点

1. 年会定于 1 月 18 日在公司食堂举办。
2. 下午 3 点开始签到。
"""


def write_temp_kb(root: Path) -> Path:
    """写一个三篇文档的小知识库，跟仓库里的 knowledge_base 无关。"""
    kb = root / "kb"
    kb.mkdir()
    (kb / "KB-901_差旅报销制度.md").write_text(DOC_REIMBURSE, encoding="utf-8")
    (kb / "KB-902_差旅住宿标准.md").write_text(DOC_HOTEL, encoding="utf-8")
    (kb / "KB-903_年会通知.md").write_text(DOC_PARTY, encoding="utf-8")
    return kb


# 每篇都短到只切出一块：用来把 Bug #7（切块压平）的影响彻底隔离开。
# 压平只会丢掉「同一篇里除最后一块以外的块」，单块文档没有这种块，
# 于是下面这几条断言只可能因为分词问题而红。
DOC_REFUND = """# 退款规则

外卖订单在送达后 24 小时内可以申请退款，超过 24 小时需联系人工客服处理。
"""

DOC_DISCOUNT = """# 员工折扣

员工本人到店消费享 7 折，员工折扣不与活动叠加，活动商品按活动价结算。
"""


def write_flat_kb(root: Path) -> Path:
    """单块文档的小知识库，专门用来测分词对 BM25 / coverage 的影响。"""
    kb = root / "flat-kb"
    kb.mkdir()
    (kb / "KB-911_退款规则.md").write_text(DOC_REFUND, encoding="utf-8")
    (kb / "KB-912_员工折扣.md").write_text(DOC_DISCOUNT, encoding="utf-8")
    return kb


# ------------------------------------------------------------------ 1. 纯中文


def test_chinese_sentence_splits_into_multiple_terms():
    """中文句子必须切成多个词，而不是整句一个词。"""
    terms = tokenize("净营业额怎么算")

    assert len(terms) > 1, "中文句子只切出 %d 个词：%s（还在按空白切）" % (len(terms), terms)
    assert "净营业额怎么算" not in terms, "整句原样成了一个词，倒排表里永远查不到"


def test_chinese_terms_are_not_whole_sentences():
    """每个中文词的长度都要小于整句，否则等于没切。"""
    sentence = "外卖订单多久内可以申请退款"
    terms = tokenize(sentence)

    assert terms, "中文问句切不出任何词"
    assert all(len(term) < len(sentence) for term in terms), (
        "切出了与整句等长的词：%s" % [t for t in terms if len(t) == len(sentence)]
    )


# ------------------------------------------------------------------ 2. 单字


def test_single_chinese_char_stays_whole():
    """单个汉字不该被拆成空，也不该被丢掉。"""
    assert tokenize("店") == ["店"]
    assert "店" in tokenize("S04 店")


def test_single_char_query_is_searchable():
    """单字查询至少在词表里能站住脚，不被吞成空列表。"""
    assert tokenize("雨")


# -------------------------------------------------------------- 3. 中英混合


def test_mixed_chinese_and_latin_kept_apart():
    """中英混排要各自成词，英文不能被中文粘连。"""
    terms = tokenize("牛肉poke 含哪些过敏原")

    assert "poke" in terms, "英文词 beef/poke 这类没有单独成词：%s" % terms
    assert "牛肉" in terms, "中文部分没有切成二元组：%s" % terms
    assert "牛肉poke" not in terms, "中英黏在一起成了一个词"


# ------------------------------------------------- 4. 大小写与全角字符规范化


def test_case_and_fullwidth_normalised():
    """全角转半角、统一小写，两种写法必须切出同一组词。"""
    assert tokenize("ＰＯＫＥ") == tokenize("poke") == ["poke"]
    assert tokenize("Beef  Poke") == tokenize("beef poke")


def test_fullwidth_cjk_punctuation_removed():
    """全角标点属于噪声，不能混进词里。"""
    assert tokenize("，退款。") == tokenize("退款")


# ------------------------------------------- 5. 英文、数字、门店编号的完整性


@pytest.mark.parametrize(
    "text,expected",
    [
        ("S04", ["s04"]),
        ("s04", ["s04"]),
        ("618", ["618"]),
        ("500", ["500"]),
        ("HU-8842", ["hu", "8842"]),
        ("miso ramen", ["miso", "ramen"]),
    ],
)
def test_latin_digits_and_codes_not_split(text, expected):
    """英文词、数字、门店编号必须整体保留——拆开就再也匹配不上。"""
    assert tokenize(text) == expected


def test_store_code_not_broken_into_letters():
    """`s04` 拆成 `s` 和 `04` 会让所有门店编号互相命中。"""
    terms = tokenize("S04 六月停业几天")

    assert "s04" in terms
    assert "s" not in terms
    assert "04" not in terms


# -------------------------------------------------------- 6. 标点与空字符串


@pytest.mark.parametrize("text", ["", "   ", "\n\t ", "，。！？；：", "—— ……”"])
def test_punctuation_and_blank_produce_no_terms(text):
    """纯标点或空白必须切出空列表，不能产出一个标点词。"""
    assert tokenize(text) == []


def test_empty_query_has_no_content_terms():
    assert content_tokens("") == []


# ---------------------------------------------- 7. 查询与文档用同一套分词方式


def test_query_terms_appear_in_document_terms():
    """查询词的切分结果必须与文档一致，否则索引里永远找不到。"""
    document = "外卖订单在订单送达后 24 小时内可以申请退款。"
    document_terms = set(tokenize(document))

    for term in tokenize("外卖订单"):
        assert term in document_terms, (
            "查询词 %r 在文档词表里不存在，两边的分词口径不一致" % term
        )


def test_query_and_document_share_store_code_token():
    document = "S03 门店六月停业两天，原因是设备检修。"
    assert set(tokenize("S03")).issubset(set(tokenize(document)))


# ------------------------------------- 8. 独立小知识库上的真实 BM25 与排序


def test_real_bm25_gives_positive_score_and_ranks_gold(tmp_path):
    """纯中文问句在小知识库上必须打出正分，并把正确文档排在第一。

    用单块文档（`write_flat_kb`），把 Bug #7 的切块压平挡在外面：
    否则标准答案所在的中段根本不进索引，这条会因切块问题而红，
    两个缺陷就分不开了。
    """
    from datetime import date

    from kbqa.retriever import Retriever

    kb = write_flat_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)
    result = Retriever(index, date(2026, 9, 1)).search("外卖订单多久内可以申请退款", top_k=3)

    ranked = result.ranked
    assert ranked, "一条真正命中的片段都没有（分数全为 0，全靠补齐）"
    assert ranked[0].score > 0, "纯中文问句打出的分数是 %r" % ranked[0].score
    assert ranked[0].doc_id == "KB-911", (
        "排在第一的是 %s，不是讲退款时限的 KB-911" % ranked[0].doc_id
    )


def test_unrelated_query_scores_zero_on_small_kb(tmp_path):
    """一个词都不沾的问句不该产生正分——否则分数没有区分度。"""
    from datetime import date

    from kbqa.retriever import Retriever

    kb = write_flat_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)
    result = Retriever(index, date(2026, 9, 1)).search("zzzqqq 无关词", top_k=3)

    assert all(hit.score == 0.0 for hit in result.hits), "无关问句不该拿到正分"
    assert result.coverage == 0.0


# ------------------------------------------------- 9. coverage 与拒答阈值影响


def test_coverage_uses_same_tokenizer_as_index(tmp_path):
    """覆盖率必须建立在同一套分词上，否则算出来的覆盖率恒为 0。

    定位片段时刻意挑一句「附则」里的原文——那是文档最后一块，无论如何
    都在索引里。不用中段独有内容做锚点，否则这条断言会被 Bug #7 的
    切块压平拖下水，两个缺陷的修复就没法分开验证了。
    """
    kb = write_temp_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)

    position = next(
        i for i, chunk in enumerate(index.chunks) if "由财务部负责解释" in chunk.text
    )
    matched = index.coverage(content_tokens("财务部负责解释"), position)
    unrelated = index.coverage(content_tokens("天气心情食堂"), position)

    assert matched > 0.0, "与片段高度重合的问句覆盖率是 0，分词口径没对齐"
    assert matched > unrelated


def test_vocab_coverage_separates_known_from_unknown(tmp_path):
    """词表覆盖率要能分开「知识库里有的词」和「一个都没有的词」。

    同样用单块文档：`vocab_coverage` 数的是词在索引里的文档频次，
    若文档被切成多块而中段又被压平，真实词会凭空消失、覆盖率假性偏低。
    """
    kb = write_flat_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)
    facts = DocFacts(index)

    known = facts.vocab_coverage("外卖订单多久内可以申请退款")
    unknown = facts.vocab_coverage("年终奖什么时候发放")

    assert known > 0.5, "真实问句的词表覆盖率只有 %.2f，拒答硬门限会把它误杀" % known
    assert unknown < known, "未知问句(%.2f)的覆盖率不低于真实问句(%.2f)" % (unknown, known)


def test_stop_char_bigrams_are_dropped():
    """两个字都是虚词的二元组要丢掉，否则覆盖率被“什么时候”这类词撑高。"""
    kept = content_tokens("怎么办")

    assert "怎么" not in kept, "虚词二元组 `怎么` 没被过滤：%s" % kept
    assert kept, "不能把整句都丢光"


def test_pure_stop_words_leave_no_content_terms():
    assert content_tokens("多少") == []


# ------------------------------------------------------------- 10. 切块不干扰


def test_tokenizer_is_context_free_across_document_and_chunk(tmp_path):
    """同一句正文，单独切和放在切块里切，词集合必须一样。

    这条是防护性的：它盯的是「分词会不会依赖上下文」。现在就能通过，
    留着是为了防止以后有人把分词改成按整块做统计、导致同一句话
    在文档侧和查询侧切出不同结果。

    注意只取正文段落，不取 markdown 标题行——`#`、`>` 这类标记本来
    就不属于正文，切块里也不会保留，用它断言会得到与分词无关的假失败。
    """
    kb = write_temp_kb(tmp_path)
    documents, _ = load_knowledge_base(kb)
    sentence = "出差结束后 10 个工作日内提交发票。"

    standalone = set(tokenize(sentence))
    from_chunks: set[str] = set()
    for chunk in chunk_documents(documents):
        from_chunks.update(tokenize(chunk.text))

    assert standalone, "这句话切不出任何词"
    assert standalone <= from_chunks, (
        "文档侧切出 %s，切块侧少了 %s" % (sorted(standalone), sorted(standalone - from_chunks))
    )
