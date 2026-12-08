"""文档加载的回归测试：格式白名单、正文提取、编码兜底、跳过告警。

前六个用例都在 tmp_path 里造知识库；最后一个读真实 knowledge_base/（只读），
用来确认「目录里有多少篇 KB 编号文档，索引里就该有多少篇」，
期望值按文件动态计算，不写死数字。
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from kbqa.loader import SUPPORTED_SUFFIXES, load_knowledge_base

#: 契约 §0：doc_id 由文件名前缀决定，与文件格式无关。
#: 知识库里实际存在这三种格式，三种都必须能进索引。
INDEXABLE_SUFFIXES = {".md", ".markdown", ".txt", ".html"}

REFUND_MD = """KB-901

# 退款政策

外卖订单在送达后 24 小时内可以申请退款。
"""

ORDER_TXT = """KB-902

# 营业时间调整

自 2026-08-15 起，门店营业时间调整为 10:00-22:00。
"""

FAQ_HTML = """<!DOCTYPE html>
<html><head>
<title>常见问题 FAQ - 合味餐饮</title>
<style>.brand{color:#7030a0}</style>
<script>var tracker = "不该出现的内联脚本";</script>
</head>
<body>
<nav>首页 | 关于我们 | 门店查询</nav>
<h1>常见问题 FAQ</h1>
<p>怎么开发票？</p>
<p>发票在小程序“我的订单”里自助开具，通常几分钟内送到邮箱。</p>
<ul><li>门店不提供纸质发票。</li></ul>
<footer>版权所有 合味餐饮</footer>
</body></html>
"""


def make_kb(root: Path, files: dict[str, str | bytes]) -> Path:
    kb = root / "knowledge_base"
    kb.mkdir(parents=True, exist_ok=True)
    for name, body in files.items():
        target = kb / name
        if isinstance(body, bytes):
            target.write_bytes(body)
        else:
            target.write_text(body, encoding="utf-8")
    return kb


def test_markdown_txt_html_all_load(tmp_path: Path) -> None:
    kb = make_kb(
        tmp_path,
        {
            "KB-901_退款政策.md": REFUND_MD,
            "KB-902_营业时间调整.txt": ORDER_TXT,
            "KB-903_常见问题FAQ.html": FAQ_HTML,
        },
    )
    docs, _ = load_knowledge_base(kb)
    loaded = {doc.doc_id: doc for doc in docs}
    assert set(loaded) == {"KB-901", "KB-902", "KB-903"}
    assert loaded["KB-901"].fmt == "md"
    assert loaded["KB-902"].fmt == "txt"
    assert loaded["KB-903"].fmt == "html"
    assert "营业时间" in loaded["KB-902"].text
    assert "怎么开发票" in loaded["KB-903"].text


def test_html_extracts_visible_text_only(tmp_path: Path) -> None:
    kb = make_kb(tmp_path, {"KB-903_常见问题FAQ.html": FAQ_HTML})
    docs, _ = load_knowledge_base(kb)
    assert len(docs) == 1
    document = docs[0]
    # 可见正文要留下
    assert "怎么开发票" in document.text
    assert "自助开具" in document.text
    assert "门店不提供纸质发票" in document.text
    # 不可见内容要丢掉
    assert "不该出现的内联脚本" not in document.text
    assert "color:#7030a0" not in document.text
    assert "版权所有" not in document.text
    # 标题取 <title>，去掉站点后缀
    assert document.title == "常见问题 FAQ"


def test_gbk_encoded_txt_is_decoded(tmp_path: Path) -> None:
    """KB-062 是 GBK 导出的，UTF-8 解不开时必须回落到 GB18030。"""
    body = "KB-905\n\n# 旧OA导出通知\n\n门店营业时间调整为十点至二十二点。\n"
    kb = make_kb(tmp_path, {"KB-905_旧OA导出通知.txt": body.encode("gb18030")})
    with pytest.raises(UnicodeDecodeError):
        body.encode("gb18030").decode("utf-8")  # 前提：这份内容确实不是 UTF-8
    docs, warnings = load_knowledge_base(kb)
    assert len(docs) == 1
    assert "营业时间调整为十点" in docs[0].text
    assert not any("解不开" in item for item in warnings)


def test_unsupported_suffixes_skipped_with_one_aggregated_warning(tmp_path: Path) -> None:
    """不支持的格式要跳过，但不能刷屏：按后缀汇总成一条告警。"""
    kb = make_kb(
        tmp_path,
        {
            "KB-901_退款政策.md": REFUND_MD,
            "KB-910_旧表格.docx": b"PK\x03\x04binary",
            "KB-911_合同扫描.docx": b"PK\x03\x04binary",
            "KB-912_报表.pdf": b"%PDF-1.7 binary",
        },
    )
    docs, warnings = load_knowledge_base(kb)
    assert [doc.doc_id for doc in docs] == ["KB-901"]
    aggregated = [item for item in warnings if "不支持" in item]
    assert len(aggregated) == 1, "不支持的格式应汇总为一条告警，实际：%r" % warnings
    assert ".docx×2" in aggregated[0]
    assert ".pdf×1" in aggregated[0]


def test_file_without_doc_id_not_indexed(tmp_path: Path) -> None:
    kb = make_kb(
        tmp_path,
        {
            "KB-901_退款政策.md": REFUND_MD,
            "README.md": "# 知识库说明\n\n这里是索引说明，不是业务文档。\n",
        },
    )
    docs, warnings = load_knowledge_base(kb)
    assert [doc.doc_id for doc in docs] == ["KB-901"]
    assert any("没有 KB 编号" in item and "README.md" in item for item in warnings)


def test_hidden_files_are_ignored(tmp_path: Path) -> None:
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": REFUND_MD, ".DS_Store": b"\x00\x01"})
    docs, warnings = load_knowledge_base(kb)
    assert [doc.doc_id for doc in docs] == ["KB-901"]
    assert not any("DS_Store" in item for item in warnings)


def test_real_knowledge_base_loads_every_numbered_document() -> None:
    """真实知识库里有多少篇 KB 编号文档，索引里就该有多少篇（不写死数字）。"""
    kb = Path(__file__).resolve().parents[2] / "knowledge_base"
    if not kb.is_dir():
        pytest.skip("找不到真实知识库目录：%s" % kb)
    expected = {
        match.group(1)
        for path in kb.rglob("*")
        if path.is_file()
        and path.suffix.lower() in INDEXABLE_SUFFIXES
        and (match := re.match(r"^(KB-\d+)", path.name))
    }
    docs, _ = load_knowledge_base(kb)
    actual = {doc.doc_id for doc in docs}
    assert expected, "真实知识库里没有扫到任何编号文档，测试本身失效"
    assert actual == expected, "缺少：%s" % sorted(expected - actual)
    assert SUPPORTED_SUFFIXES >= {".md", ".markdown", ".txt", ".html"}
