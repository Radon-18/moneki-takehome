"""测试夹具。

检索这块在测试里换成固定返回，这样 API 测试不用跟着知识库一起改，跑起来也快。
替换必须是**局部**的：`monkeypatch` 在测试结束时会自动还原，
所以别的测试（尤其是真实检索引擎的测试）不会被桩实现污染。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

FAKE_TEXT = "退款政策 v2 > 三、时限：外卖订单在订单送达后 24 小时内可以申请退款。"


@pytest.fixture
def client(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("VAR_DIR", str(tmp_path_factory.mktemp("var")))
    for key in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
        monkeypatch.delenv(key, raising=False)

    from fastapi.testclient import TestClient

    from kbqa import retriever as retriever_module
    from kbqa import server

    def fake_search(self, query, top_k=5, **kwargs):
        hit = retriever_module.Hit(
            doc_id="KB-013",
            chunk_id="KB-013#1",
            score=42.0,
            text=FAKE_TEXT,
            source_text=FAKE_TEXT,
            meta={"title": "退款政策 v2", "status": "现行"},
        )
        return retriever_module.SearchResult(
            hits=[hit][:top_k],
            query=query,
            terms=[],
            expansions=[],
            filtered=[],
            coverage=1.0,
        )

    monkeypatch.setattr(retriever_module.Retriever, "search", fake_search)
    return TestClient(server.app)
