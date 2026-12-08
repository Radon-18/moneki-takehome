"""测试基建的隔离性：`client` 夹具不能把桩实现泄漏给别的测试。

`conftest.py` 为了不依赖真实知识库，会把 `Retriever.search` 整个换成固定返回。
这个替换必须是**局部**的：一旦泄漏出去，之后所有走检索引擎的测试测的都是桩，
红绿都不可信（真实症状是「同一个测试文件单跑通过、全仓跑失败」）。
"""

from __future__ import annotations

from kbqa.retriever import Retriever

#: 收集阶段抓一份真实现，用来判断有没有被换掉。
_ORIGINAL = Retriever.search


def test_api_call_uses_stubbed_retriever(client):
    """这个测试确实用到了桩：任何 query 都返回 KB-013、分数 42.0。"""
    response = client.post("/api/retrieve", json={"query": "随便问点什么", "top_k": 1})

    assert response.status_code == 200
    first = response.json()["results"][0]
    assert first["doc_id"] == "KB-013"
    assert first["score"] == 42.0


def test_retriever_search_is_real_after_client_teardown():
    """桩必须随夹具一起消失，否则后续测试测的是假实现。"""
    assert Retriever.search is _ORIGINAL, (
        "`client` 夹具把 Retriever.search 换掉了却没还原："
        "此后任何检索测试都在测桩实现"
    )
