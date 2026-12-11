"""Bug #12 补充验收：企业三场景 + 三版本自构知识库的六个时间边界。

真实检索链路：真实知识库（只读复制到 tmp_path）、真实 BM25 索引、真实 Retriever，
通过 /api/retrieve 发请求；不打桩替换检索结果。
"""

import shutil
import sqlite3
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from kbqa import config, server
from kbqa.timeparse import parse_time

REPO = Path(__file__).resolve().parents[2]
TODAY = date(2026, 9, 1)


def _isolate(tmp_path, monkeypatch, kb_dir):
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
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("KB_DIR", str(kb_dir))
    monkeypatch.setenv("VAR_DIR", str(tmp_path / "var"))
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    monkeypatch.setattr(config, "PROJECT_DIR", tmp_path)
    monkeypatch.setattr(server, "_service", None)


def _copy_real_kb(tmp_path):
    kb = tmp_path / "kb"
    shutil.copytree(REPO / "knowledge_base", kb)
    return kb


def _hits(client, query, top_k=5):
    response = client.post("/api/retrieve", json={"query": query, "top_k": top_k})
    assert response.status_code == 200
    return response.json()["results"]


def _assert_ranked(hits, expected, excluded=()):
    """检查正确版本的排名、匹配分数、降序，以及错误版本被过滤。"""
    assert hits, "检索结果不应为空"
    assert hits[0]["doc_id"] == expected, "正确版本应排第一"
    assert hits[0]["score"] > 0, "正确版本应有真实正分数"
    scores = [h["score"] for h in hits]
    assert scores == sorted(scores, reverse=True), "结果应按分数降序"
    ids = {h["doc_id"] for h in hits}
    assert not (set(excluded) & ids), "错误版本不应出现在结果里"
    assert all(h["chunk_id"].startswith(h["doc_id"] + "#") for h in hits)
    return ids


# ---- 企业场景 1 / 2：另一份同结构数据下的历史版本 ----

@pytest.mark.parametrize(
    "query, expected, excluded",
    [
        pytest.param("2026年5月的外卖订单退款政策是怎样规定的", "KB-012", ("KB-013",),
                     id="2026-05-退款-v1"),
        pytest.param("2026年6月会员储值满500元有什么优惠", "KB-010", ("KB-011",),
                     id="2026-06-储值-v1"),
    ],
)
def test_enterprise_historical_scenarios(tmp_path, monkeypatch, query, expected, excluded):
    _isolate(tmp_path, monkeypatch, _copy_real_kb(tmp_path))
    with TestClient(server.app) as client:
        hits = _hits(client, query)
    _assert_ranked(hits, expected, excluded)
    assert expected in {h["doc_id"] for h in hits[:5]}


def test_enterprise_third_version_keeps_kb013_for_july(tmp_path, monkeypatch):
    """企业场景 3：临时库新增退款政策第三版、KB-013 标已废止，7 月仍应含 KB-013。"""
    kb = _copy_real_kb(tmp_path)
    p13 = kb / "policies" / "KB-013_退款政策_v2.md"
    text = p13.read_text(encoding="utf-8")
    text = text.replace("status: 现行", "status: 已废止", 1)
    text = text.replace("effective_from: 2026-06-15",
                        "effective_from: 2026-06-15\nsuperseded_by: KB-070", 1)
    p13.write_text(text, encoding="utf-8")
    # KB-070 是当前知识库里没有被占用的编号；第三版自 2026-08-01 起生效。
    (kb / "policies" / "KB-070_退款政策_v3.md").write_text(
        "---\ndoc_id: KB-070\ntitle: 退款政策 v3\ntype: 政策\nstatus: 现行\n"
        "effective_from: 2026-08-01\nupdated_at: 2026-08-01\n---\n"
        "# 退款政策 v3\n自本版起外卖退款需上传凭证照片，审批改由区域运营复核。\n",
        encoding="utf-8",
    )
    _isolate(tmp_path, monkeypatch, kb)
    with TestClient(server.app) as client:
        july = _hits(client, "今年7月的退款政策是怎样规定的")
        august = _hits(client, "今年8月的退款政策是怎样规定的")
        svc = server.service()
        july_spec = parse_time("今年7月的退款政策是怎样规定的", TODAY)
        august_spec = parse_time("今年8月的退款政策是怎样规定的", TODAY)
        july_diag = svc.retriever.search(
            "今年7月的退款政策是怎样规定的", top_k=5,
            as_of=july_spec.as_of or TODAY, historical=False,
        )
        august_diag = svc.retriever.search(
            "今年8月的退款政策是怎样规定的", top_k=5,
            as_of=august_spec.as_of or TODAY, historical=False,
        )
    _assert_ranked(july, "KB-013", ("KB-070", "KB-012"))
    assert "KB-013" in {h["doc_id"] for h in july[:5]}
    july_reasons = {item["doc_id"]: item["reason"] for item in july_diag.filtered}
    assert "KB-070" in july_reasons and "才生效" in july_reasons["KB-070"]
    assert "KB-013" not in july_reasons, "7 月时 KB-013 仍是有效版本，不应被排除"
    # 8 月已过切换点，应换成第三版。
    _assert_ranked(august, "KB-070", ("KB-013",))
    august_reasons = {item["doc_id"]: item["reason"] for item in august_diag.filtered}
    assert "KB-013" in august_reasons and "KB-070" in august_reasons["KB-013"]


# ---- 三版本自构知识库：不同编号、主题、日期 ----

def _write_tri_version_kb(kb_dir):
    policies = kb_dir / "policies"
    policies.mkdir(parents=True, exist_ok=True)
    (policies / "KB-951_冷链设备保养规程v1.md").write_text(
        "---\ndoc_id: KB-951\ntitle: 冷链设备保养规程 v1\ntype: 手册\nstatus: 已废止\n"
        "effective_from: 2025-03-01\nsuperseded_by: KB-952\n---\n"
        "# 冷链设备保养规程 v1\n冷库压缩机每月巡检一次，月度记录纸质归档，除霜每周一次。\n",
        encoding="utf-8",
    )
    (policies / "KB-952_冷链设备保养规程v2.md").write_text(
        "---\ndoc_id: KB-952\ntitle: 冷链设备保养规程 v2\ntype: 手册\nstatus: 现行\n"
        "effective_from: 2026-06-16\nsuperseded_by: KB-953\n---\n"
        "# 冷链设备保养规程 v2\n冷库压缩机每半月巡检一次，月度记录改为系统录入，除霜每三日一次。\n",
        encoding="utf-8",
    )
    (policies / "KB-953_冷链设备保养规程v3.md").write_text(
        "---\ndoc_id: KB-953\ntitle: 冷链设备保养规程 v3\ntype: 手册\nstatus: 现行\n"
        "effective_from: 2027-01-01\n---\n"
        "# 冷链设备保养规程 v3\n冷库压缩机加装远程监测后按告警巡检，除霜由系统自动排程。\n",
        encoding="utf-8",
    )
    return kb_dir


@pytest.mark.parametrize(
    "query, expected, excluded, id_note",
    [
        pytest.param("2026年6月15日的冷链设备保养规程有哪些要求", "KB-951",
                     ("KB-952", "KB-953"), "版本切换前一天", id="day-before-switch"),
        pytest.param("2026年6月16日的冷链设备保养规程有哪些要求", "KB-952",
                     ("KB-951", "KB-953"), "版本切换当天", id="switch-day"),
        pytest.param("现在冷链设备保养规程怎么执行", "KB-952",
                     ("KB-951", "KB-953"), "当前政策", id="current-policy"),
        pytest.param("冷链设备保养规程有哪些要求", "KB-952",
                     ("KB-951", "KB-953"), "无明确时间", id="no-explicit-time"),
        pytest.param("2026年12月的冷链设备保养规程有哪些要求", "KB-952",
                     ("KB-951", "KB-953"), "未来尚未生效的政策（12月）", id="future-dec"),
        pytest.param("2027年2月的冷链设备保养规程有哪些要求", "KB-952",
                     ("KB-951", "KB-953"), "未来尚未生效的政策（次年2月）", id="future-feb"),
        pytest.param("2026年6月的冷链设备保养规程有哪些要求", "KB-952",
                     ("KB-951", "KB-953"), "月中换版的月份查询", id="mid-month-switch-month"),
    ],
)
def test_tri_version_time_boundaries(tmp_path, monkeypatch, query, expected, excluded, id_note):
    """真实检索链路：正确版本排名/分数、降序、错误版本过滤。"""
    _isolate(tmp_path, monkeypatch, _write_tri_version_kb(tmp_path / "kb"))
    with TestClient(server.app) as client:
        hits = _hits(client, query)
        svc = server.service()
        spec = parse_time(query, TODAY)
        diagnostic = svc.retriever.search(
            query, top_k=5, as_of=spec.as_of or TODAY, historical=False
        )
    _assert_ranked(hits, expected, excluded)
    reasons = {item["doc_id"]: item["reason"] for item in diagnostic.filtered}
    for wrong in excluded:
        assert wrong in reasons, "%s 应被元数据过滤并留下原因" % wrong
