"""有效销售明细只包含正金额销售行和负金额退款行。"""

import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from kbqa import config, server


def write_pos_database(path, amounts):
    """写一店一商品的原始 POS 库；每行订单号不同，防止七字段去重干扰计数。"""
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE stores (store_id TEXT, store_name TEXT, category TEXT, district TEXT);
            CREATE TABLE products (product_id TEXT, product_name TEXT, product_category TEXT, unit_price REAL);
            CREATE TABLE sales (order_id TEXT, date TEXT, store_id TEXT, product_id TEXT,
                                qty TEXT, amount TEXT, payment TEXT);
            INSERT INTO stores VALUES ('S81', '测试门店', '餐饮', '东区');
            INSERT INTO products VALUES ('P81', '测试商品', '餐品', 12);
        """)
        db.executemany(
            "INSERT INTO sales VALUES (?, '2026-08-18', 'S81', 'P81', '1', ?, '现金')",
            [(f"test-{n}", amount) for n, amount in enumerate(amounts, start=1)],
        )
        db.commit()


@pytest.mark.parametrize(
    "amounts, kept_rows, sale_rows, refund_rows",
    [
        pytest.param(["0.00", "¥0.00", "0", "12.00", "-3.00"], 5, 1, 1, id="mixed"),
        pytest.param(["0.00", "¥0.00", "0"], 3, 0, 0, id="zero-only"),
        pytest.param([""], 0, 0, 0, id="empty"),
        pytest.param(["12.00", "-3.00"], 2, 1, 1, id="sale-and-refund"),
    ],
)
def test_health_counts_only_sales_and_refunds(
    tmp_path, monkeypatch, amounts, kept_rows, sale_rows, refund_rows
):
    write_pos_database(tmp_path / "pos.db", amounts)
    kb_dir = tmp_path / "kb"
    kb_dir.mkdir()
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(config, "PROJECT_DIR", tmp_path)  # 隔离固定在代码目录下的索引缓存
    monkeypatch.setattr(server, "_service", None)  # 让真实服务按本用例的新库初始化

    with TestClient(server.app) as client:
        response = client.get("/api/health")
    assert response.status_code == 200
    health = response.json()
    report = health["cleaning_report"]
    assert report["raw_rows"] == len(amounts)
    assert report["kept_rows"] == kept_rows
    assert report["removed"]["2_empty_amount"] == len(amounts) - kept_rows
    assert (health["valid_sales_rows"], report["kept_sales_rows"], report["kept_refund_rows"]) == (
        sale_rows + refund_rows, sale_rows, refund_rows
    )
