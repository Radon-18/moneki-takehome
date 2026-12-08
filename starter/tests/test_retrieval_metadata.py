"""检索的元数据过滤与排序：三条对外承诺的回归测试。

契约 §4 只说了「按相关性从高到低」，但检索质量还依赖两件元数据：
  - 已废止的旧版本不能被当成现行规定答出来（`superseded_by`）；
  - 声明只适用于某些门店的文档，问到别的门店时不该出现（`stores`）。
这两条错了，分数再高也是错答案，而 22 题公开集恰好没有覆盖它们。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from kbqa.index import load_index
from kbqa.loader import load_knowledge_base
from kbqa.retriever import Retriever

DOC_V2 = """---
title: 指标口径手册 v2
effective_from: 2026-01-01
superseded_by: KB-932
---
# 指标口径手册 v2

## 一、净营业额

净营业额只统计销售行，退款单独列示，不冲减营业额。有效订单数按明细行数计。
"""

DOC_V3 = """---
title: 指标口径手册 v3
effective_from: 2026-06-01
---
# 指标口径手册 v3

## 一、净营业额

净营业额等于销售行金额加上退款行金额（退款为负），退款金额取绝对值单列。
有效订单数按销售行的 order_id 去重。
"""

DOC_STORE = """---
title: S03 门店临时停业通知
stores: [S03]
effective_from: 2026-06-01
---
# S03 门店临时停业通知

S03 门店因设备检修，六月停业两天，六月三日恢复营业。
"""

DOC_OTHER = """---
title: 发票开具说明
effective_from: 2026-01-01
---
# 发票开具说明

顾客需要发票时，在订单完成页填写抬头与税号，财务在三个工作日内开出电子发票。
"""


def write_kb(root: Path) -> Path:
    kb = root / "kb"
    kb.mkdir()
    (kb / "KB-931_指标口径v2.md").write_text(DOC_V2, encoding="utf-8")
    (kb / "KB-932_指标口径v3.md").write_text(DOC_V3, encoding="utf-8")
    (kb / "KB-933_S03停业.md").write_text(DOC_STORE, encoding="utf-8")
    (kb / "KB-934_发票.md").write_text(DOC_OTHER, encoding="utf-8")
    return kb


def build(root: Path) -> tuple[Retriever, list[dict]]:
    kb = write_kb(root)
    index = load_index(kb, root / "index.json", rebuild=True)
    documents, _ = load_knowledge_base(kb)
    return Retriever(index, date(2026, 9, 1)), documents


def test_superseded_version_is_excluded(tmp_path):
    """问现行口径时，已废止的 v2 不能出现在结果里。"""
    retriever, _ = build(tmp_path)
    result = retriever.search("净营业额怎么算", top_k=5)

    docs = [hit.doc_id for hit in result.hits]
    assert "KB-931" not in docs, "已废止的 v2 仍然出现在结果里：%s" % docs
    reasons = {item["doc_id"]: item["reason"] for item in result.filtered}
    assert "KB-931" in reasons and "取代" in reasons["KB-931"], (
        "排除原因没记录清楚：%s" % reasons
    )


def test_superseded_version_comes_back_when_asked_historically(tmp_path):
    """明确问“以前那一版”时，旧版本必须能被取回，否则历史问题永远无解。"""
    retriever, _ = build(tmp_path)
    result = retriever.search("净营业额怎么算", top_k=5, historical=True)

    docs = [hit.doc_id for hit in result.hits]
    assert "KB-931" in docs, "问了旧口径却取不回 v2：%s" % docs


def test_store_specific_document_is_filtered_for_other_store(tmp_path):
    """只适用于 S03 的通知，问到 S01 时不该出现。"""
    retriever, _ = build(tmp_path)
    result = retriever.search("六月停业", top_k=5, store_id="S01")

    docs = [hit.doc_id for hit in result.hits]
    assert "KB-933" not in docs, "S03 专属通知被 S01 的问题检索到了：%s" % docs


def test_store_specific_document_is_kept_for_its_own_store(tmp_path):
    """问到 S03 时，这份通知必须能被检索到。"""
    retriever, _ = build(tmp_path)
    result = retriever.search("六月停业", top_k=5, store_id="S03")

    docs = [hit.doc_id for hit in result.hits]
    assert "KB-933" in docs, "S03 专属通知在自己的门店问题里消失了：%s" % docs


def test_true_hits_are_sorted_by_score_descending(tmp_path):
    """真正命中的片段必须按分数从高到低，不能依赖插入顺序。"""
    retriever, _ = build(tmp_path)
    result = retriever.search("净营业额 退款 金额", top_k=5)

    ranked = [hit.score for hit in result.ranked]
    assert ranked == sorted(ranked, reverse=True), "真实命中没有按分数排序：%s" % ranked
    assert all(score > 0 for score in ranked), "ranked 里混进了 0 分的补齐项"
