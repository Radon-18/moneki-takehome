"""`/api/health` 的计数回归测试。

契约 §1：`kb_docs` 是「实际进入索引的文档数，不是目录里的文件数」。
这里不启动 uvicorn，直接把构造好的依赖喂给 `Service.health`，
所以测试快、也不依赖真实数据库。
"""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

from kbqa.loader import load_knowledge_base
from kbqa.service import Service


def make_service_view(kb_dir, indexed_ids: list[str]):
    """造一个只够 health() 用的 Service 替身。"""
    index = SimpleNamespace(
        docs_meta={doc_id: {"doc_id": doc_id} for doc_id in indexed_ids},
        chunks=[object() for _ in indexed_ids],
        key="0" * 64,
        warnings=[],
    )
    tools = SimpleNamespace(cleaning_report=lambda: {}, valid_sales_rows=lambda: 0)
    settings = SimpleNamespace(kb_dir=kb_dir, llm_mode="mock", today=date(2026, 9, 1))
    return SimpleNamespace(
        settings=settings,
        tools=tools,
        index=index,
        data_period={"start": "2026-05-01", "end": "2026-08-31"},
    )


def test_health_reports_indexed_docs_not_directory_files(tmp_path) -> None:
    """目录里 10 个文件，索引里只有 3 篇文档，kb_docs 必须是 3。"""
    kb = tmp_path / "knowledge_base"
    kb.mkdir()
    for number in range(10):
        (kb / ("附件_%02d.md" % number)).write_text("说明文件", encoding="utf-8")

    payload = Service.health(make_service_view(kb, ["KB-901", "KB-902", "KB-903"]))

    assert payload["kb_docs"] == 3
    assert payload["kb_chunks"] == 3


def test_health_counts_match_loaded_documents(tmp_path) -> None:
    """用真实 loader 造知识库，kb_docs 必须等于加载出来的文档数。"""
    kb = tmp_path / "knowledge_base"
    (kb / "policies").mkdir(parents=True)
    (kb / "policies" / "KB-901_退款政策.md").write_text(
        "KB-901\n\n# 退款政策\n\n外卖订单 24 小时内可退。\n", encoding="utf-8"
    )
    (kb / "KB-902_营业时间.txt").write_text(
        "KB-902\n\n# 营业时间\n\n自 2026-08-15 起调整。\n", encoding="utf-8"
    )
    (kb / "KB-903_常见问题FAQ.html").write_text(
        "<html><head><title>FAQ</title></head><body><p>怎么开发票</p></body></html>",
        encoding="utf-8",
    )
    # 三个干扰文件：README 没有编号，docx 后缀不支持，隐藏文件不算
    (kb / "README.md").write_text("# 说明\n\n不是业务文档。\n", encoding="utf-8")
    (kb / "KB-904_旧表格.docx").write_bytes(b"PK\x03\x04binary")
    (kb / ".DS_Store").write_bytes(b"\x00")

    documents, _ = load_knowledge_base(kb)
    indexed = [doc.doc_id for doc in documents]
    assert sorted(indexed) == ["KB-901", "KB-902", "KB-903"]

    directory_files = sum(1 for path in kb.rglob("*") if path.is_file())
    assert directory_files == 6, "前提：目录里共有 6 个文件"

    payload = Service.health(make_service_view(kb, indexed))

    assert payload["kb_docs"] == len(documents) == 3
    assert payload["kb_docs"] != directory_files, "kb_docs 不应等于目录文件数"
