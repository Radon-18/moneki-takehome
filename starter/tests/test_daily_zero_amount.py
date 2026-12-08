"""daily 的零金额边界（独立于 summary 口径修复的一个小问题）。

KB-001 §4：销售行是 `amount > 0`，退款行是 `amount < 0`。
金额恰好为 0 的行两者都不是——它不进净额（加 0）、不计订单、不进销量。

`cleaning.py` 的六条剔除规则不会删掉这类行（空金额才删，0 是合法值），
`is_refund` 又只区分 `< 0`，所以零金额行在库里躺着且 `is_refund = 0`。
按 `is_refund = 0` 统计订单数，就会把它算成一单。

当前真实数据里 0 条零金额行，所以线上数字暂时没受影响；
但第二轮会换数据，这条边界必须在这里锁死。
"""

from __future__ import annotations

import sqlite3

import pytest

from kbqa.cleaning import _SCHEMA as CLEAN_SCHEMA
from kbqa.tools import DataTools

STORES = [("S01", "一号店", "快餐", "东区")]
PRODUCTS = [("P01", "招牌饭", "主食", 10.0), ("P02", "卤味饭", "主食", 12.0)]


@pytest.fixture()
def make_tools(tmp_path):
    created = []

    def factory(rows):
        path = tmp_path / "clean.db"
        if path.exists():
            path.unlink()
        conn = sqlite3.connect(path)
        conn.executescript(CLEAN_SCHEMA)
        conn.executemany("INSERT INTO stores VALUES (?,?,?,?)", STORES)
        conn.executemany("INSERT INTO products VALUES (?,?,?,?)", PRODUCTS)
        conn.executemany("INSERT INTO sales_clean VALUES (?,?,?,?,?,?,?,?)", rows)
        conn.commit()
        conn.close()
        instance = DataTools(path)
        created.append(instance)
        return instance

    yield factory
    for instance in created:
        instance.close()


def test_zero_amount_order_not_counted_per_day(make_tools):
    """同一天里有一个金额为 0 的订单，它不该被算进当天订单数。"""
    t = make_tools([
        ("ORD-Z", "2026-06-10", "S01", "P01", 5, 0, "微信", 0),
        ("ORD-Y", "2026-06-10", "S01", "P02", 3, 1000, "微信", 0),
    ])
    day = t.daily_metrics("2026-06-10", "2026-06-10")["days"][0]
    assert day["net_revenue"] == 10.0
    assert day["orders"] == 1, "只有 ORD-Y 是销售行；ORD-Z 金额为 0，不是销售行"
    assert day["aov"] == 10.0


def test_day_with_only_zero_amount_rows(make_tools):
    """整天只有零金额行：净额 0、订单 0、客单价 null。"""
    t = make_tools([("ORD-Z", "2026-06-11", "S01", "P01", 2, 0, "微信", 0)])
    day = t.daily_metrics("2026-06-11", "2026-06-11")["days"][0]
    assert day["net_revenue"] == 0.0
    assert day["orders"] == 0
    assert day["aov"] is None, "有效订单为 0 时客单价应为 null，而不是 0.0"


def test_daily_and_summary_agree_with_zero_amount_rows(make_tools):
    """同一区间里 daily 加总必须等于 summary，零金额行不能把两边拆开。"""
    t = make_tools([
        ("ORD-Z", "2026-06-10", "S01", "P01", 5, 0, "微信", 0),
        ("ORD-Y", "2026-06-10", "S01", "P02", 3, 1000, "微信", 0),
        ("ORD-X", "2026-06-11", "S01", "P01", 1, 1500, "微信", 0),
        ("ORD-X", "2026-06-11", "S01", "P01", 1, -500, "微信", 1),
    ])
    days = t.daily_metrics("2026-06-01", "2026-06-30")["days"]
    summary = t.query_metrics("2026-06-01", "2026-06-30")
    assert sum(d["net_revenue"] for d in days) == summary["net_revenue"] == 20.0
    assert sum(d["orders"] for d in days) == summary["orders"] == 2
