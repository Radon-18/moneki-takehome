"""Bug #8 回归测试：拒答闸门对「关键词都沾一点、但知识库没讲这件事」太松。

现象：`公司年会什么时候办` 这类问题，问句里的「公司」「什么时候」在知识库里
都有（覆盖率算出来 0.50），检索也能靠这些通用词凑到十几分，于是被判成
「库里讲过」并硬答，引到了一份《供应商名录》。

判断依据是 `answerer._should_refuse` 的两个信号：
  - `vocab`：问句的内容词有多少在整个知识库词表里出现过；
  - `top_score`：检索最高分，衡量「有没有哪篇文档确实在谈这件事」。
低覆盖率 + 低检索分 = 库里没有这件事，必须拒答；两者只要有一样站得住，就该作答。

这组测试直接测这条判定规则本身，不依赖真实知识库。
"""

from __future__ import annotations

from kbqa.answerer import Answerer, RETRIEVAL_SOFT_GATE, VOCAB_HARD_GATE


class _Facts:
    """只提供词表覆盖率，别的一律不碰。"""

    def __init__(self, vocab: float) -> None:
        self._vocab = vocab

    def vocab_coverage(self, text: str) -> float:  # noqa: ARG002 - 只要返回值
        return self._vocab


class _Plan:
    """`_should_refuse` 只读 slots 与 standalone。"""

    def __init__(self, question: str = "测试问句") -> None:
        self.slots: dict[str, str] = {}
        self.standalone = question


def refuse(vocab: float, top_score: float) -> str | None:
    answerer = object.__new__(Answerer)
    answerer.facts = _Facts(vocab)
    return answerer._should_refuse(_Plan(), 0.5, top_score)


def test_middling_vocab_with_weak_retrieval_is_refused():
    """覆盖率刚过半、检索分又不够高 —— 这正是「公司年会什么时候办」的样子。"""
    assert refuse(0.50, RETRIEVAL_SOFT_GATE * 0.99) is not None, (
        "覆盖率 0.50、检索分不到 %.1f 还被放行，说明闸门把通用词当成了“库里讲过”"
        % RETRIEVAL_SOFT_GATE
    )


def test_middling_vocab_with_strong_retrieval_is_answered():
    """覆盖率一般，但确实有一篇文档高度相关，就该照答，别过度拒答。"""
    assert refuse(0.50, RETRIEVAL_SOFT_GATE * 5) is None


def test_high_vocab_with_weak_retrieval_is_answered():
    """问句的词在知识库里普遍存在，即使分数不高也不该拒。"""
    assert refuse(0.75, RETRIEVAL_SOFT_GATE * 0.5) is None


def test_unseen_words_are_always_refused():
    """词表覆盖率低于硬门限，检索分再高也拒：语料里压根没有这些词。"""
    assert refuse(VOCAB_HARD_GATE * 0.4, RETRIEVAL_SOFT_GATE * 10) is not None


def test_low_vocab_with_strong_retrieval_is_answered():
    """覆盖率低但检索确实命中了（别名词典、英文文档等），不能被硬门限误杀。"""
    assert refuse(0.40, RETRIEVAL_SOFT_GATE * 2.5) is None
