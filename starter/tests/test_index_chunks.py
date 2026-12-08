"""Bug #7 回归测试：索引切块被压平。

现状：`index.build_index` 里有这么一行

    chunks = list({chunk.doc_id: chunk for chunk in chunk_documents(documents)}.values())

拿 `doc_id` 当字典键，同一篇文档的多个切块互相覆盖，最后每篇只剩一个
（字典保序，留下的是遍历到的最后一个，也就是 `#N` 最大的那块）。后果是
正文大面积进不了索引，文档中间的内容根本检索不到。

`chunk_documents` 本身没有问题，`retriever` 也已经用 `MAX_CHUNKS_PER_DOC`
把「一篇文档只占 top-k 一格」管住了——索引层这次去重是纯损失。

这组测试不写死任何具体数量（不依赖仓库里有多少篇文档、多少块），
全部用临时小知识库现算。检索相关的那条用纯 ASCII 标记做查询词，
这样它只受切块影响、不受分词影响，两个缺陷的修复可以分开验证。
"""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from kbqa.chunker import chunk_document, chunk_documents
from kbqa.index import load_index, save_index
from kbqa.loader import load_knowledge_base
from kbqa.retriever import Retriever

#: 同 test_tokenizer_cjk.py：conftest 的 `client` 夹具会全局替换
#: `Retriever.search` 且不还原，这里每次测试前装回真实现，
#: 免得本文件的检索断言随用例顺序失灵。
_REAL_SEARCH = Retriever.search


@pytest.fixture(autouse=True)
def real_retriever_search():
    saved = Retriever.search
    Retriever.search = _REAL_SEARCH
    yield
    Retriever.search = saved

# 每篇都切成多块；中间那节藏一个纯 ASCII 标记，专供检索断言用。
DOC_LONG = """# 差旅报销制度

制定部门：财务部

## 一、总则

1. 本制度适用于全体正式员工与实习生。
2. 所有报销必须凭合规发票。

## 二、审批流程

1. 出差前填写申请单，由直属主管审批。
2. 预算超过 5000 元的需二次审批。

## 三、提交时限

1. 出差结束后 10 个工作日内提交发票。
2. 流程编号 MIDDLEMARK7788 仅用于核对。

## 四、附则

本制度由财务部负责解释。
"""

DOC_SECOND = """# 差旅住宿标准

## 一、标准

1. 一线城市每晚不超过 500 元。
2. 其他城市每晚不超过 350 元。

## 二、超标处理

1. 超标部分由个人承担。
"""


def write_temp_kb(root: Path) -> Path:
    kb = root / "kb"
    kb.mkdir()
    (kb / "KB-901_差旅报销制度.md").write_text(DOC_LONG, encoding="utf-8")
    (kb / "KB-902_差旅住宿标准.md").write_text(DOC_SECOND, encoding="utf-8")
    return kb


def build(root: Path):
    kb = write_temp_kb(root)
    index = load_index(kb, root / "index.json", rebuild=True)
    documents, _ = load_knowledge_base(kb)
    return kb, index, documents


# ------------------------------------------------- 1. 同一文档的切块全部保留


def test_every_chunk_of_a_document_is_indexed(tmp_path):
    """一篇文档切出几块，索引里就该有几块。"""
    _, index, documents = build(tmp_path)
    document = next(d for d in documents if d.doc_id == "KB-901")
    expected = [chunk.chunk_id for chunk in chunk_document(document)]
    actual = [chunk.chunk_id for chunk in index.chunks if chunk.doc_id == "KB-901"]

    assert len(expected) > 1, "测试前提：这篇文档本来就该切成多块"
    assert actual == expected, "索引里只剩 %s，切块输出是 %s" % (actual, expected)


def test_surviving_chunk_is_not_only_the_last_one(tmp_path):
    """压平的典型症状是每篇只留最后一块，这里直接把它钉住。"""
    _, index, documents = build(tmp_path)
    document = next(d for d in documents if d.doc_id == "KB-901")
    all_ids = [chunk.chunk_id for chunk in chunk_document(document)]
    indexed = {chunk.chunk_id for chunk in index.chunks if chunk.doc_id == "KB-901"}

    assert all_ids[0] in indexed, "第一篇切块 %s 没进索引" % all_ids[0]
    assert all_ids[-1] in indexed, "最后一篇切块 %s 没进索引" % all_ids[-1]


def test_middle_chunk_is_present(tmp_path):
    """文档中段既不是第一篇也不是最后一篇，最容易在压平里被吃掉。"""
    _, index, documents = build(tmp_path)
    document = next(d for d in documents if d.doc_id == "KB-901")
    all_ids = [chunk.chunk_id for chunk in chunk_document(document)]
    middle = all_ids[1:-1]
    indexed = {chunk.chunk_id for chunk in index.chunks if chunk.doc_id == "KB-901"}

    assert middle, "测试前提：至少要有三块"
    assert all(chunk_id in indexed for chunk_id in middle), (
        "中段切块丢失：%s" % [c for c in middle if c not in indexed]
    )


# --------------------------------------------- 2. 不同文档的切块不互相覆盖


def test_documents_do_not_overwrite_each_other(tmp_path):
    """按 doc_id 去重时，不同文档不该互相影响；每篇都要有块留下。"""
    _, index, documents = build(tmp_path)
    indexed_docs = {chunk.doc_id for chunk in index.chunks}

    assert indexed_docs == {document.doc_id for document in documents}


def test_each_document_keeps_all_its_chunks(tmp_path):
    """逐篇核对：没有哪一篇被别的文档挤掉切块。"""
    _, index, documents = build(tmp_path)
    for document in documents:
        expected = len(chunk_document(document))
        actual = sum(1 for chunk in index.chunks if chunk.doc_id == document.doc_id)
        assert actual == expected, "%s 期望 %d 块，索引里只有 %d 块" % (
            document.doc_id,
            expected,
            actual,
        )


# ---------------------------------------------------------- 3. chunk_id 唯一


def test_chunk_ids_are_unique(tmp_path):
    """chunk_id 是契约里的返回字段，重复会让引用无法定位。"""
    _, index, _ = build(tmp_path)
    ids = [chunk.chunk_id for chunk in index.chunks]

    assert len(ids) == len(set(ids)), "重复的 chunk_id：%s" % (
        sorted({i for i in ids if ids.count(i) > 1})
    )


def test_chunk_ids_are_contiguous_within_document(tmp_path):
    """文档内编号必须 1..N 连续；只剩一个 `#5` 就说明前四块被吞了。"""
    _, index, documents = build(tmp_path)
    for document in documents:
        numbers = [
            int(chunk.chunk_id.split("#")[1])
            for chunk in index.chunks
            if chunk.doc_id == document.doc_id
        ]
        assert numbers == list(range(1, len(numbers) + 1)), (
            "%s 的编号是 %s，不连续" % (document.doc_id, numbers)
        )


# -------------------------------------------- 4. 片段数与 chunk_documents 一致


def test_index_chunk_count_matches_chunker_output(tmp_path):
    """索引片段数必须等于切块函数的真实输出，差值就是被吞掉的内容。"""
    _, index, documents = build(tmp_path)
    expected = len(chunk_documents(documents))

    assert len(index.chunks) == expected, "索引 %d 块，切块输出 %d 块，丢了 %d 块" % (
        len(index.chunks),
        expected,
        expected - len(index.chunks),
    )


def test_index_is_not_one_chunk_per_document(tmp_path):
    """片段数不该等于文档数——相等就意味着每篇只留了一块。"""
    _, index, documents = build(tmp_path)

    assert len(index.chunks) > len(documents), (
        "片段数 %d 等于文档数 %d，切块被压平了" % (len(index.chunks), len(documents))
    )


# ---------------------------------------------------- 5. 文档中间内容可被检索


def test_middle_chunk_content_is_retrievable(tmp_path):
    """中段独有的 ASCII 标记必须能被检索到。

    查询词只用 ASCII，所以这条断言只受切块影响：分词还没修也能通过。
    """
    _, index, _ = build(tmp_path)
    result = Retriever(index, date(2026, 9, 1)).search("MIDDLEMARK7788", top_k=3)

    hits = [hit for hit in result.ranked if hit.doc_id == "KB-901"]
    assert hits, "KB-901 一条真正命中的片段都没有"
    assert any("MIDDLEMARK7788" in hit.text for hit in hits), (
        "命中的片段里没有中段标记，说明中段内容不在索引里"
    )


def test_retrieval_returns_real_scores_not_padding(tmp_path):
    """命中必须是真的，不能靠补齐凑数（补齐的分数恒为 0）。"""
    _, index, _ = build(tmp_path)
    result = Retriever(index, date(2026, 9, 1)).search("MIDDLEMARK7788", top_k=3)

    assert result.ranked, "没有任何真正命中的片段，结果全靠补齐"
    assert all(hit.score > 0 for hit in result.ranked)


# --------------------------------------- 6. 缓存序列化与重载不丢切块


def test_cache_roundtrip_keeps_every_chunk(tmp_path):
    """落盘再读回来，切块一个都不能少。"""
    kb, index, documents = build(tmp_path)
    expected = [chunk.chunk_id for chunk in chunk_documents(documents)]

    assert [chunk.chunk_id for chunk in index.chunks] == expected

    path = tmp_path / "roundtrip.json"
    save_index(index, path)
    reloaded = load_index(kb, path)

    assert reloaded.key == index.key, "缓存键对不上，重载会走重建"
    assert [chunk.chunk_id for chunk in reloaded.chunks] == expected
    assert reloaded.chunks[1].text == index.chunks[1].text, "缓存里的片段正文被改动过"


def test_cache_roundtrip_keeps_search_scores(tmp_path):
    """重载前后同一次查询的分数必须一致，否则缓存不可信。"""
    kb, index, _ = build(tmp_path)
    before = Retriever(index, date(2026, 9, 1)).search("MIDDLEMARK7788", top_k=3)

    assert before.ranked, "重载前就没命中，后面的对比没有意义"

    path = tmp_path / "roundtrip-scores.json"
    save_index(index, path)
    after = Retriever(load_index(kb, path), date(2026, 9, 1)).search(
        "MIDDLEMARK7788", top_k=3
    )

    assert [hit.chunk_id for hit in before.ranked] == [hit.chunk_id for hit in after.ranked]
    assert [round(hit.score, 6) for hit in before.ranked] == [
        round(hit.score, 6) for hit in after.ranked
    ]
