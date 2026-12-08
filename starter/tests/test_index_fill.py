"""Bug #9 回归测试：补齐阶段把同一篇文档的多个片段塞进 top-k。

`retriever.search` 挑片段时有 `MAX_CHUNKS_PER_DOC = 1`，一篇文档最多占一格；
但命中不足 `top_k` 时进入补齐分支，原先先补「有分但没被选中的片段」，
而这些片段往往属于已经占位的那篇文档，于是一篇文档在 top-5 里出现三次。

契约 §4 只要求「恰好 top_k 条、按相关性从高到低」，没有禁止重复文档；
但从可读性和「多给几篇候选」的角度，补齐应先铺满不同文档，再回头重复。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

from kbqa.chunker import chunk_document
from kbqa.index import load_index
from kbqa.loader import load_knowledge_base
from kbqa.retriever import Retriever

SECTION = (
    "第{n}条 关于标签打印与物料核对的说明：本店所有外带杯贴、封口贴、打包袋一律使用当期"
    "模板，打印前核对门店编码与日期，发现模板过期立即停用并报备运营部。每日闭店前由当班"
    "负责人复核剩余物料数量，登记在《物料日盘表》上，差异超过五份的当天说明原因。"
    "本条流程编号 ALPHAMARK7788-{n}，仅用于内部核对，不作为对外凭证。"
)

DOC_MANY = "# 门店物料管理办法\n\n" + "\n\n".join(
    "## 第 %d 节\n\n%s" % (n, SECTION.format(n=n)) for n in range(1, 5)
)

DOC_OTHER = """# 差旅住宿标准

## 一、标准

1. 一线城市每晚不超过 500 元。
2. 其他城市每晚不超过 350 元。
"""

DOC_THIRD = """# 员工餐制度

## 一、标准

1. 每班次每人 1 份员工餐，限 30 元以内。
"""


def write_kb(root: Path) -> Path:
    kb = root / "kb"
    kb.mkdir()
    (kb / "KB-921_物料管理.md").write_text(DOC_MANY, encoding="utf-8")
    (kb / "KB-922_住宿标准.md").write_text(DOC_OTHER, encoding="utf-8")
    (kb / "KB-923_员工餐.md").write_text(DOC_THIRD, encoding="utf-8")
    return kb


def test_padding_prefers_distinct_documents(tmp_path):
    """命中不足 top_k 时，补齐要先铺不同文档，再重复同一篇。"""
    kb = write_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)
    documents, _ = load_knowledge_base(kb)
    first = next(d for d in documents if d.doc_id == "KB-921")
    assert len(chunk_document(first)) > 1, "测试前提：这篇文档本来就切成多块"

    result = Retriever(index, date(2026, 9, 1)).search("ALPHAMARK7788", top_k=5)
    doc_ids = [hit.doc_id for hit in result.hits]

    assert len(doc_ids) == 5, "契约 §4 要求恰好 top_k 条"
    assert len(set(doc_ids[:3])) == 3, (
        "前 3 条只覆盖了 %d 篇文档：%s（同一篇被重复补位）"
        % (len(set(doc_ids[:3])), doc_ids)
    )


def test_scores_stay_descending_after_padding(tmp_path):
    """补齐之后整体要重新按分数排，不能把 0 分的补位项排到前面。"""
    kb = write_kb(tmp_path)
    index = load_index(kb, tmp_path / "index.json", rebuild=True)

    result = Retriever(index, date(2026, 9, 1)).search("ALPHAMARK7788", top_k=5)
    scores = [hit.score for hit in result.hits]

    assert scores == sorted(scores, reverse=True), "补齐后没有按分数重排：%s" % scores
