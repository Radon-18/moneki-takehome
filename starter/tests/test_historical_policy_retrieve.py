"""按查询时间选当时生效的政策版本；/api/retrieve 与 /api/chat 口径一致。"""

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from kbqa import config, server


def _write_kb(kb_dir):
    """两个版本的同一份制度：v2 已废止并由 v3 取代，v3 自 2026-05-01 生效。"""
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / "KB-931_差旅报销制度v2.md").write_text(
        "---\ntitle: 差旅报销制度 2025 版\ntype: 手册\nstatus: 已废止\n"
        "effective_from: 2025-09-01\nsuperseded_by: KB-932\n---\n"
        "# 差旅报销制度 2025 版\n差旅住宿标准每晚上限 300 元，需部门主管签字。\n",
        encoding="utf-8",
    )
    (kb_dir / "KB-932_差旅报销制度v3.md").write_text(
        "---\ntitle: 差旅报销制度 2026 版\ntype: 手册\nstatus: 现行\n"
        "effective_from: 2026-05-01\n---\n"
        "# 差旅报销制度 2026 版\n差旅住宿标准每晚上限 500 元，需附电子发票。\n",
        encoding="utf-8",
    )
    return kb_dir


def _isolate(tmp_path, monkeypatch):
    with closing(sqlite3.connect(tmp_path / "pos.db")) as db:
        db.executescript("""
            CREATE TABLE stores (store_id TEXT, store_name TEXT, category TEXT, district TEXT);
            CREATE TABLE products (product_id TEXT, product_name TEXT, product_category TEXT, unit_price REAL);
            CREATE TABLE sales (order_id TEXT, date TEXT, store_id TEXT, product_id TEXT,
                                qty TEXT, amount TEXT, payment TEXT);
            INSERT INTO stores VALUES ('S81', '测试门店', '餐饮', '东区');
            INSERT INTO products VALUES ('P81', '测试商品', '餐品', 12);
            INSERT INTO sales VALUES ('test-1', '2026-08-18', 'S81', 'P81', '1', '12.00', '现金');
        """)
        db.commit()
    kb_dir = _write_kb(tmp_path / "kb")
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(config, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server, "_service", None)
    return kb_dir


@pytest.mark.parametrize(
    "query, expected, excluded",
    [
        pytest.param("2025年10月的差旅住宿标准是多少", "KB-931", "KB-932", id="historical"),
        pytest.param("现在差旅住宿标准是多少", "KB-932", "KB-931", id="current"),
    ],
)
def test_retrieve_selects_version_effective_at_query_time(
    tmp_path, monkeypatch, query, expected, excluded
):
    _isolate(tmp_path, monkeypatch)
    with TestClient(server.app) as client:
        response = client.post("/api/retrieve", json={"query": query, "top_k": 5})
    assert response.status_code == 200
    hits = response.json()["results"]
    assert hits
    assert hits[0]["doc_id"] == expected
    assert excluded not in {hit["doc_id"] for hit in hits}


def test_retrieve_and_chat_agree_on_historical_policy(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    query = "2025年10月的差旅住宿标准是多少"
    with TestClient(server.app) as client:
        retrieve = client.post("/api/retrieve", json={"query": query, "top_k": 5})
        chat = client.post("/api/chat", json={"question": query})
    assert retrieve.status_code == chat.status_code == 200
    cited = {item["doc_id"] for item in chat.json()["citations"]}
    top = {hit["doc_id"] for hit in retrieve.json()["results"][:1]}
    assert cited
    assert top == cited
