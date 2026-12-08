"""指标口径（KB-001 §4）的回归测试。

全部用自造的 `sales_clean` 小表，期望值手算，不引用公开评测的任何答案。
被测对象是 `kbqa.tools.DataTools`，直接对着临时库调用，不起服务。

覆盖：多行订单、销售+退款、纯退款区间、退款归属日期、退款数量扣减、
空区间、零金额归属、门店+商品组合筛选、日期闭区间、客单价舍入、
summary 与 daily 同粒度一致、以及 query_metrics 的四个调用方。
"""

from __future__ import annotations

import sqlite3

import pytest

from kbqa.cleaning import _SCHEMA as CLEAN_SCHEMA
from kbqa.tools import DataTools

STORES = [("S01", "一号店", "快餐", "东区"), ("S02", "二号店", "快餐", "西区")]
PRODUCTS = [("P01", "招牌饭", "主食", 10.0), ("P02", "卤味饭", "主食", 12.0)]


def build_db(tmp_path, rows):
    """建一个干净的清洗库：表结构与生产一致，只灌入本用例需要的行。"""
    path = tmp_path / "clean.db"
    conn = sqlite3.connect(path)
    conn.executescript(CLEAN_SCHEMA)
    conn.executemany("INSERT INTO stores VALUES (?,?,?,?)", STORES)
    conn.executemany("INSERT INTO products VALUES (?,?,?,?)", PRODUCTS)
    conn.executemany("INSERT INTO sales_clean VALUES (?,?,?,?,?,?,?,?)", rows)
    conn.commit()
    conn.close()
    return path


@pytest.fixture()
def tools(tmp_path):
    created = []

    def factory(rows):
        path = build_db(tmp_path, rows)
        instance = DataTools(path)
        created.append(instance)
        return instance

    yield factory
    for instance in created:
        instance.close()


def sale(order_id, day, product_id="P01", qty=1, cents=1000, store="S01", payment="微信"):
    """销售行：amount > 0，is_refund = 0。"""
    return (order_id, day, store, product_id, qty, cents, payment, 0)


def refund(order_id, day, product_id="P01", qty=1, cents=-1000, store="S01", payment="微信"):
    """退款行：amount < 0，is_refund = 1，qty 在库里存的是正数。"""
    return (order_id, day, store, product_id, qty, cents, payment, 1)


# 1. 多行订单
def test_multi_line_order_counts_once(tools):
    t = tools([
        sale("ORD-1", "2026-06-01", "P01", qty=2, cents=2000),
        sale("ORD-1", "2026-06-01", "P02", qty=3, cents=3000),
    ])
    m = t.query_metrics("2026-06-01", "2026-06-30")
    assert m["net_revenue"] == 50.0
    assert m["refund_amount"] == 0.0
    assert m["orders"] == 1, "一张订单点两个菜只算 1 单"
    assert m["qty"] == 5
    assert m["aov"] == 50.0


# 2. 同一订单同时有销售和退款
def test_sale_and_refund_in_same_order(tools):
    t = tools([
        sale("ORD-2", "2026-06-01", qty=2, cents=3000),
        refund("ORD-2", "2026-06-03", qty=1, cents=-1500),
    ])
    m = t.query_metrics("2026-06-01", "2026-06-30")
    assert m["net_revenue"] == 15.0, "退款计数入净营业额（30.00 - 15.00）"
    assert m["refund_amount"] == 15.0, "退款金额取绝对值"
    assert m["orders"] == 1, "退款行不单独计为订单"
    assert m["qty"] == 1, "销量 = 销售 2 件 - 退款 1 件"
    assert m["aov"] == 15.0


# 3. 只有退款、没有销售的区间
def test_refund_only_range(tools):
    t = tools([refund("ORD-3", "2026-06-05", qty=2, cents=-2200)])
    m = t.query_metrics("2026-06-01", "2026-06-30")
    assert m["net_revenue"] == -22.0
    assert m["refund_amount"] == 22.0
    assert m["orders"] == 0
    assert m["qty"] == -2, "退款数量从销量里扣"
    assert m["aov"] is None, "有效订单为 0 时客单价无定义，返回 null 而不是 0"


# 4. 退款按自己的日期归属，不回溯原单
def test_refund_attributed_to_its_own_date(tools):
    t = tools([
        sale("ORD-4", "2026-06-01", qty=1, cents=2200),
        refund("ORD-4", "2026-06-05", qty=1, cents=-2200),
    ])
    first = t.query_metrics("2026-06-01", "2026-06-01")
    assert (first["net_revenue"], first["refund_amount"], first["orders"], first["qty"]) == (22.0, 0.0, 1, 1)

    later = t.query_metrics("2026-06-05", "2026-06-05")
    assert (later["net_revenue"], later["refund_amount"], later["orders"], later["qty"]) == (-22.0, 22.0, 0, -1)
    assert later["aov"] is None

    whole = t.query_metrics("2026-06-01", "2026-06-30")
    assert (whole["net_revenue"], whole["refund_amount"], whole["orders"], whole["qty"]) == (0.0, 22.0, 1, 0)
    assert whole["aov"] == 0.0, "净额为 0 但仍有 1 单时，客单价是 0.0 而非 null"


# 5. 退款数量在库里是正数，统计时要减
def test_refund_qty_is_subtracted_not_added(tools):
    t = tools([
        sale("ORD-5", "2026-06-01", qty=3, cents=3000),
        refund("ORD-5", "2026-06-02", qty=2, cents=-1000),
    ])
    m = t.query_metrics("2026-06-01", "2026-06-30")
    assert m["qty"] == 1, "3 - 2 = 1；若直接 SUM(qty) 会得到 5"


# 6. 完全没有记录的区间
def test_empty_range(tools):
    t = tools([])
    m = t.query_metrics("2026-09-01", "2026-09-30")
    assert m["net_revenue"] == 0.0
    assert m["refund_amount"] == 0.0
    assert m["orders"] == 0
    assert m["qty"] == 0
    assert m["aov"] is None


# 7. 零金额记录的归属（KB-001 §4：销售行 amount>0、退款行 amount<0，零金额两者都不是）
def test_zero_amount_row_is_neither_sale_nor_refund(tools):
    t = tools([
        ("ORD-Z", "2026-06-10", "S01", "P01", 5, 0, "微信", 0),   # 金额为 0，qty 5
        sale("ORD-Y", "2026-06-10", "P02", qty=3, cents=1000),
    ])
    m = t.query_metrics("2026-06-10", "2026-06-10")
    assert m["net_revenue"] == 10.0, "零金额对净额没有影响，但行本身要保留"
    assert m["refund_amount"] == 0.0
    assert m["orders"] == 1, "ORD-Z 不是销售行，不能计为订单"
    assert m["qty"] == 3, "ORD-Z 的 5 件不是销售也不是退款，不能进销量"
    assert m["aov"] == 10.0


# 8. 门店 + 商品组合筛选
def test_store_and_product_filter(tools):
    t = tools([
        sale("ORD-6", "2026-06-02", "P01", qty=1, cents=1000, store="S01"),
        sale("ORD-7", "2026-06-02", "P02", qty=2, cents=2000, store="S01"),
        sale("ORD-8", "2026-06-02", "P01", qty=3, cents=3000, store="S02"),
        sale("ORD-9", "2026-06-02", "P01", qty=1, cents=1500, store="S01"),
        refund("ORD-9", "2026-06-02", "P01", qty=1, cents=-500, store="S01"),
    ])
    m = t.query_metrics("2026-06-01", "2026-06-30", store_id=" s01 ", product_id="p01")
    assert m["net_revenue"] == 20.0, "S01+P01：10.00 + 15.00 - 5.00"
    assert m["refund_amount"] == 5.0
    assert m["orders"] == 2, "ORD-6 与 ORD-9"
    assert m["qty"] == 1, "1 + 1 - 1"


# 9. 日期闭区间：两端都要算进去
def test_date_range_is_closed_interval(tools):
    t = tools([
        sale("ORD-A", "2026-05-31", qty=1, cents=4000),
        sale("ORD-B", "2026-06-01", qty=1, cents=1000),
        sale("ORD-C", "2026-06-15", qty=1, cents=2000),
        sale("ORD-D", "2026-06-30", qty=1, cents=3000),
        sale("ORD-E", "2026-07-01", qty=1, cents=5000),
    ])
    assert t.query_metrics("2026-06-01", "2026-06-01")["net_revenue"] == 10.0
    assert t.query_metrics("2026-06-30", "2026-06-30")["net_revenue"] == 30.0
    m = t.query_metrics("2026-06-01", "2026-06-30")
    assert m["net_revenue"] == 60.0
    assert m["orders"] == 3


# 10. 客单价四舍五入（HALF_UP，不是银行家舍入）
def test_aov_rounds_half_up(tools):
    t = tools([
        sale("ORD-F", "2026-06-01", qty=1, cents=1002),
        sale("ORD-G", "2026-06-01", qty=1, cents=1003),
    ])
    m = t.query_metrics("2026-06-01", "2026-06-01")
    assert m["net_revenue"] == 20.05, "整数分求和，不丢精度"
    assert m["orders"] == 2
    assert m["aov"] == 10.03, "20.05 / 2 = 10.025 -> 四舍五入 10.03（不是 10.02）"


# 11. summary 与 daily 在同一粒度上必须一致
def test_summary_and_daily_agree_on_same_granularity(tools):
    t = tools([
        sale("ORD-H", "2026-06-01", "P01", qty=2, cents=2000),
        sale("ORD-H", "2026-06-01", "P02", qty=3, cents=3000),
        refund("ORD-H", "2026-06-03", qty=1, cents=-1000),
    ])
    summary = t.query_metrics("2026-06-01", "2026-06-01")
    day = t.daily_metrics("2026-06-01", "2026-06-01")["days"][0]
    assert day["date"] == "2026-06-01"
    assert day["net_revenue"] == summary["net_revenue"] == 50.0
    assert day["orders"] == summary["orders"] == 1
    assert day["aov"] == summary["aov"] == 50.0


# 12. query_metrics 的四个调用方，口径改完后要仍然自洽
def test_callers_stay_consistent(tools):
    t = tools([
        sale("ORD-I", "2026-06-01", "P01", qty=1, cents=1000, store="S01"),
        sale("ORD-J", "2026-06-01", "P02", qty=2, cents=2000, store="S01"),
        sale("ORD-K", "2026-06-02", "P01", qty=1, cents=1500, store="S02"),
        refund("ORD-K", "2026-06-02", "P01", qty=1, cents=-500, store="S02"),
    ])
    total = t.query_metrics("2026-06-01", "2026-06-30")
    assert (total["net_revenue"], total["orders"], total["qty"]) == (40.0, 3, 3)

    mix = t.payment_mix("2026-06-01", "2026-06-30")
    assert mix["total_net_revenue"] == total["net_revenue"]
    assert mix["total_orders"] == total["orders"]
    assert sum(p["net_revenue"] for p in mix["payments"].values()) == total["net_revenue"]
    assert sum(p["orders"] for p in mix["payments"].values()) == total["orders"]

    by_store = t.by_store("2026-06-01", "2026-06-30")
    assert sum(s["net_revenue"] for s in by_store["stores"]) == total["net_revenue"]
    assert sum(s["orders"] for s in by_store["stores"]) == total["orders"]
    assert {s["store_id"]: s["net_revenue"] for s in by_store["stores"]} == {"S01": 30.0, "S02": 10.0}

    by_cat = t.by_store_category("2026-06-01", "2026-06-30")
    assert len(by_cat["categories"]) == 1
    cat = by_cat["categories"][0]
    assert (cat["net_revenue"], cat["orders"], cat["qty"]) == (40.0, 3, 3)
    assert cat["aov"] == total["aov"]

    delta = t.compare_periods("2026-06-01", "2026-06-01", "2026-06-02", "2026-06-02")["delta"]
    assert delta["net_revenue"]["delta"] == -20.0, "06-02 净额 10.00 对比 06-01 的 30.00"
    assert delta["net_revenue"]["direction"] == "跌"
