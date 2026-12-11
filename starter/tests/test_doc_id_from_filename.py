"""契约 §0：doc_id 取自文件名开头编号；加载规则变更后索引缓存必须自动失效。"""

import json
import sqlite3
from contextlib import closing

from fastapi.testclient import TestClient

from kbqa import config, index as index_module, server
from kbqa.index import build_index, content_key


def _write_kb(kb_dir):
    """文件名编号与 front-matter 的 doc_id 故意冲突，检验谁优先。"""
    kb_dir.mkdir(parents=True, exist_ok=True)
    (kb_dir / "KB-901_差旅报销制度.md").write_text(
        "---\ndoc_id: KB-999\ntitle: 差旅报销制度\nstatus: 现行\n---\n"
        "# 差旅报销制度\n差旅住宿标准按职级分档，报销需附发票。\n",
        encoding="utf-8",
    )
    (kb_dir / "KB-902_员工折扣.md").write_text(
        "---\ntitle: 员工折扣\n---\n# 员工折扣\n员工折扣适用于门店内用。\n",
        encoding="utf-8",
    )
    return kb_dir


def _isolate(tmp_path, monkeypatch):
    """用最小真实源库 + 独立知识库，让服务从零初始化。"""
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


def test_doc_id_comes_from_filename(tmp_path, monkeypatch):
    """契约 §0：doc_id 指文件名开头的编号，与文件格式无关。"""
    _isolate(tmp_path, monkeypatch)
    with TestClient(server.app) as client:
        response = client.post("/api/retrieve", json={"query": "差旅住宿标准", "top_k": 5})
    assert response.status_code == 200
    doc_ids = {hit["doc_id"] for hit in response.json()["results"]}
    assert "KB-901" in doc_ids
    assert "KB-999" not in doc_ids


def test_loader_version_is_part_of_cache_key(tmp_path, monkeypatch):
    """改了加载规则就该换键，否则旧缓存里错误的 doc_id 会一直被读到。"""
    kb_dir = _write_kb(tmp_path / "kb")
    before = content_key(kb_dir)
    monkeypatch.setattr(index_module, "LOADER_VERSION", "another-loader-version", raising=False)
    assert content_key(kb_dir) != before


def test_stale_cache_is_rebuilt(tmp_path, monkeypatch):
    """预置一份旧加载规则写出的缓存，服务必须忽略它并重建。"""
    _isolate(tmp_path, monkeypatch)
    cache = tmp_path / ".cache" / "index.json"
    cache.parent.mkdir(parents=True, exist_ok=True)
    payload = build_index(tmp_path / "kb").to_json()
    payload["key"] = "key-written-by-the-previous-loader-version"
    cache.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    with TestClient(server.app) as client:
        response = client.post("/api/retrieve", json={"query": "差旅住宿标准", "top_k": 5})
    assert response.status_code == 200
    doc_ids = {hit["doc_id"] for hit in response.json()["results"]}
    assert "KB-901" in doc_ids
    assert "KB-999" not in doc_ids
    assert json.loads(cache.read_text(encoding="utf-8"))["key"] == content_key(tmp_path / "kb")
