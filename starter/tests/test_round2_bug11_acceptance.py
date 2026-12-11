"""Bug #11 补充验收：编号冲突、各部分口径一致性、无文件名编号的处理。

全部走真实加载器 / 真实索引 / 真实服务，不打桩替换检索结果。
知识库统一在 tmp_path 内构造，不触碰受保护的 knowledge_base/。
"""

import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from kbqa import config, server
from kbqa.index import build_index, content_key
from kbqa.loader import load_document, load_knowledge_base

A_ID = "KB-941"
B_ID = "KB-942"


def _write_kb(kb_dir):
    """A 的 front-matter 误写成 B 的编号；B 是真实编号的那篇。"""
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / (A_ID + "_差旅住宿标准.md")).write_text(
        "---\ndoc_id: %s\ntitle: 差旅住宿标准\nstatus: 现行\n---\n"
        "# 差旅住宿标准\n差旅住宿标准按职级分档，报销需附住宿发票。\n" % B_ID,
        encoding="utf-8",
    )
    (kb_dir / (B_ID + "_员工餐折扣.md")).write_text(
        "---\ntitle: 员工餐折扣\n---\n# 员工餐折扣\n员工餐折扣适用于门店内用，不与其他优惠叠加。\n",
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
            INSERT INTO stores VALUES ('S81','测试门店','餐饮','东区');
            INSERT INTO products VALUES ('P81','测试商品','餐品',12);
            INSERT INTO sales VALUES ('test-1','2026-08-18','S81','P81','1','12.00','现金');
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


def test_conflicting_header_id_both_documents_loaded(tmp_path, monkeypatch):
    """验收 1/2：两篇都进索引，不因头部误写造成的编号冲突而丢掉一篇。"""
    kb_dir = _isolate(tmp_path, monkeypatch)
    docs, warnings = load_knowledge_base(kb_dir)
    assert {d.doc_id for d in docs} == {A_ID, B_ID}
    assert not [w for w in warnings if "doc_id 重复" in w]
    by_id = {d.doc_id: d for d in docs}
    assert "差旅住宿" in by_id[A_ID].text
    assert "员工餐" in by_id[B_ID].text

    with TestClient(server.app) as client:
        hit_a = client.post("/api/retrieve", json={"query": "差旅住宿标准按职级怎么分档", "top_k": 5})
        hit_b = client.post("/api/retrieve", json={"query": "员工餐折扣适用哪些范围", "top_k": 5})
    assert hit_a.status_code == hit_b.status_code == 200
    assert hit_a.json()["results"][0]["doc_id"] == A_ID
    assert hit_b.json()["results"][0]["doc_id"] == B_ID


def test_metadata_chunk_id_index_key_and_http_use_filename_id(tmp_path, monkeypatch):
    """验收 3：文档元数据、chunk_id、索引缓存内容、真实 HTTP 响应用文件名编号。"""
    kb_dir = _isolate(tmp_path, monkeypatch)
    index = build_index(kb_dir)
    payload = index.to_json()

    assert set(index.docs_meta) == {A_ID, B_ID}
    assert set(payload["docs"]) == {A_ID, B_ID}
    assert payload["key"] == content_key(kb_dir) == index.key
    assert all(meta["doc_id"] in (A_ID, B_ID) for meta in payload["docs"].values())
    assert all(chunk["doc_id"] in (A_ID, B_ID) for chunk in payload["chunks"])
    assert all(chunk["chunk_id"].startswith(chunk["doc_id"] + "#") for chunk in payload["chunks"])
    assert all(chunk.chunk_id.startswith(chunk.doc_id + "#") for chunk in index.chunks)

    with TestClient(server.app) as client:
        response = client.post("/api/retrieve", json={"query": "差旅住宿标准", "top_k": 5})
    assert response.status_code == 200
    hits = response.json()["results"]
    assert hits and hits[0]["doc_id"] == A_ID
    assert all(h["chunk_id"].startswith(h["doc_id"] + "#") for h in hits)
    assert all(h["doc_id"] in (A_ID, B_ID) for h in hits)


def test_filename_without_kb_id_but_header_has_id(tmp_path, monkeypatch):
    """验收 4：契约 §0 / §1——没有文件名编号的文件不算文档，头部写了 doc_id 也不算。"""
    kb_dir = _isolate(tmp_path, monkeypatch)
    (kb_dir / "说明文件.md").write_text(
        "---\ndoc_id: %s\ntitle: 没有编号的说明\n---\n# 说明\n这里没有 KB 编号。\n" % B_ID,
        encoding="utf-8",
    )
    assert load_document(kb_dir / "说明文件.md") is None
    docs, warnings = load_knowledge_base(kb_dir)
    assert {d.doc_id for d in docs} == {A_ID, B_ID}
    assert any("跳过没有 KB 编号的文件：说明文件.md" in w for w in warnings)
