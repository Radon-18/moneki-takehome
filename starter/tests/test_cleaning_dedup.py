"""清洗去重（KB-001 §3.6）的回归测试。

数据全部是这里手工造的小表，期望值也是手算出来的，**没有一处引用真实库的
18168**——18168 只是拿真实数据做交叉验证用的，不进测试断言，否则第二轮换了
数据这份测试就会变成"刻舟求剑"。

七个场景（对应 KB-001 §3.6 与 §7.3）：
1. 同一订单不同商品 -> 必须全部保留
2. 同一订单同一商品但数量/金额不同 -> 必须全部保留
3. 七字段完全一致 -> 只留一条
4. 同一订单的销售行与退款行 -> 两条都保留
5. 规范化前写法不同、规范化后相同 -> 视为重复
6. 空订单号 -> 仍按七字段比对，不额外剔除
7. 不同订单号但其余字段相同 -> 不是重复
"""

from __future__ import annotations

from kbqa.cleaning import clean_rows

STORE_IDS = {"S01", "S02"}
PRODUCT_IDS = {"P01", "P02", "P03"}


def row(
    order_id="ORD-X",
    date="2026-06-01",
    store_id="S01",
    product_id="P01",
    qty="1",
    amount="10.00",
    payment="微信",
):
    """造一条原始 sales 行。原始库里七个字段全是 TEXT，这里保持一致。"""
    return {
        "order_id": order_id,
        "date": date,
        "store_id": store_id,
        "product_id": product_id,
        "qty": qty,
        "amount": amount,
        "payment": payment,
    }


def run(rows):
    kept, report = clean_rows(list(rows), STORE_IDS, PRODUCT_IDS)
    return kept, report


def test_same_order_with_different_products_all_kept():
    """一张订单点了两个菜：两行明细都合法，不能因为 order_id 相同就删掉一行。"""
    kept, report = run(
        [
            row(order_id="ORD-A", product_id="P01", qty="3", amount="96.00"),
            row(order_id="ORD-A", product_id="P02", qty="3", amount="30.00"),
        ]
    )
    assert len(kept) == 2
    assert report.removed["6_duplicate_row"] == 0
    assert [k[3] for k in kept] == ["P01", "P02"]
    assert [k[5] for k in kept] == [9600, 3000]


def test_same_order_same_product_different_qty_or_amount_kept():
    """同一商品但数量或金额不同，是两笔不同的明细，七字段没全同就不算重复。"""
    kept, report = run(
        [
            row(order_id="ORD-B", product_id="P01", qty="1", amount="10.00"),
            row(order_id="ORD-B", product_id="P01", qty="2", amount="10.00"),
            row(order_id="ORD-B", product_id="P01", qty="1", amount="12.00"),
        ]
    )
    assert len(kept) == 3
    assert report.removed["6_duplicate_row"] == 0
    assert [k[4] for k in kept] == [1, 2, 1]
    assert [k[5] for k in kept] == [1000, 1000, 1200]


def test_seven_identical_fields_are_deduped():
    """七字段一字不差才是导出重复，三条留一条。"""
    same = row(order_id="ORD-C", product_id="P03", qty="2", amount="¥18.00")
    kept, report = run([dict(same), dict(same), dict(same)])
    assert len(kept) == 1
    assert report.removed["6_duplicate_row"] == 2
    assert kept[0] == ("ORD-C", "2026-06-01", "S01", "P03", 2, 1800, "微信", 0)


def test_sale_and_refund_share_order_id_both_kept():
    """退款行沿用原单的 order_id，但日期是自己的。删掉它等于抹掉这笔退货。"""
    kept, report = run(
        [
            row(order_id="ORD-D", date="2026-06-05", product_id="P01", qty="1", amount="22.00"),
            row(order_id="ORD-D", date="2026-06-07", product_id="P01", qty="1", amount="-22.00"),
        ]
    )
    assert len(kept) == 2
    assert report.kept_sales_rows == 1
    assert report.kept_refund_rows == 1
    assert [k[7] for k in kept] == [0, 1]
    assert sum(k[5] for k in kept) == 0


def test_rows_differing_only_in_raw_format_are_deduped():
    """`¥38.00` 与 ` 38.00`、`2026/6/1` 与 `2026-06-01`、`s01 ` 与 `S01`
    规范化之后是同一个值，应该按重复处理；同一订单的另一个商品必须留下。

    前半段在修复前也是绿的（按 order_id 判重也能合并），真正变红的是后半段。
    """
    kept, report = run(
        [
            row(
                order_id="ORD-E",
                date="2026/6/1",
                store_id="s01 ",
                product_id=" p01",
                qty=" 2 ",
                amount="¥38.00",
                payment="微信 ",
            ),
            row(
                order_id=" ORD-E",
                date="2026-06-01",
                store_id="S01",
                product_id="P01",
                qty="2",
                amount=" 38.00",
                payment="微信",
            ),
            row(order_id="ORD-E", product_id="P02", qty="1", amount="5.00"),
        ]
    )
    assert len(kept) == 2
    assert report.removed["6_duplicate_row"] == 1
    assert kept[0] == ("ORD-E", "2026-06-01", "S01", "P01", 2, 3800, "微信", 0)
    assert kept[1][3] == "P02"


def test_blank_order_id_compared_by_full_key():
    """空订单号规范化为空串，不额外剔除；两条空号但商品不同的行都得留下。"""
    kept, report = run(
        [
            row(order_id="", product_id="P01", qty="1", amount="10.00"),
            row(order_id="", product_id="P02", qty="1", amount="10.00"),
            row(order_id="", product_id="P01", qty="1", amount="10.00"),
            row(order_id=None, product_id="P01", qty="1", amount="10.00"),
        ]
    )
    assert len(kept) == 2
    assert report.removed["6_duplicate_row"] == 2
    assert [k[3] for k in kept] == ["P01", "P02"]
    assert all(k[0] == "" for k in kept)


def test_different_order_ids_same_fields_all_kept():
    """其余六个字段都一样、只有订单号不同：是两笔订单，不是重复。"""
    kept, report = run(
        [
            row(order_id="ORD-F1", product_id="P02", qty="1", amount="10.00"),
            row(order_id="ORD-F2", product_id="P02", qty="1", amount="10.00"),
        ]
    )
    assert len(kept) == 2
    assert report.removed["6_duplicate_row"] == 0


def test_mixed_dataset_counts_and_amounts():
    """混合小表：一单两商品 + 一组真重复 + 一对销售/退款 + 一组规范化重复。

    手算结果：保留 5 行（4 销售 + 1 退款），去重删 2 行，
    净额 15000 分（150.00 元），销售合计 17200 分，退款合计 -2200 分。
    """
    kept, report = run(
        [
            row(order_id="ORD-A", product_id="P01", qty="2", amount="¥96.00"),
            row(order_id="ORD-A", product_id="P02", qty="3", amount="30.00"),
            row(order_id="ORD-A", product_id="P01", qty="2", amount="¥96.00"),  # 字面重复
            row(order_id="ORD-B", date="2026-06-05", product_id="P01", qty="1", amount="22.00"),
            row(order_id="ORD-B", date="2026-06-07", product_id="P01", qty="1", amount="-22.00"),
            row(order_id="ORD-C", date="2026-06-10", product_id="P02", qty="1", amount=" 24.00 "),
            row(order_id="ORD-C", date="2026-06-10", product_id="P02", qty="1", amount="¥24"),  # 规范化后重复
        ]
    )
    assert report.raw_rows == 7
    assert report.kept_rows == 5
    assert report.kept_sales_rows == 4
    assert report.kept_refund_rows == 1
    assert report.removed["6_duplicate_row"] == 2
    assert [k[0] for k in kept] == ["ORD-A", "ORD-A", "ORD-B", "ORD-B", "ORD-C"]
    assert [k[5] for k in kept] == [9600, 3000, 2200, -2200, 2400]
    assert sum(k[5] for k in kept) == 15000
    assert sum(k[5] for k in kept if k[7] == 0) == 17200
    assert sum(k[5] for k in kept if k[7] == 1) == -2200
    # 其余五道剔除规则不应误伤任何一行
    for reason in ("1_unparseable_date", "2_empty_amount", "3_qty_le_zero",
                   "4_store_not_in_stores", "5_product_not_in_products"):
        assert report.removed[reason] == 0, "第 %s 道规则误删了本不该删的行" % reason
