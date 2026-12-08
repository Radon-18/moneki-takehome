"""索引缓存失效的回归测试。

全部在 pytest 的临时目录里造知识库，既不读也不写仓库里的
knowledge_base/ 与 starter/.cache/，跑测试不会影响真实产物。
"""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from kbqa.index import content_key, load_index

DOC_REFUND = """KB-901

# 退款政策

外卖订单在送达后 24 小时内可以申请退款，超过时限不再受理。
"""

DOC_SHIFT = """KB-902

# 排班规则

门店每周一提交下一周的排班表，由区域经理审核后生效。
"""

DOC_COMPLAINT = """KB-903

# 投诉处理

顾客投诉需在 48 小时内首次回复，并在系统里登记处理结果。
"""


def make_kb(root: Path, docs: dict[str, str]) -> Path:
    """在 root 下造一个 knowledge_base 目录。"""
    kb = root / "knowledge_base"
    kb.mkdir(parents=True, exist_ok=True)
    for name, body in docs.items():
        (kb / name).write_text(body, encoding="utf-8")
    return kb


def test_key_changes_when_document_added(tmp_path: Path) -> None:
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    before = content_key(kb)
    (kb / "KB-902_排班规则.md").write_text(DOC_SHIFT, encoding="utf-8")
    assert content_key(kb) != before


def test_key_changes_when_document_removed(tmp_path: Path) -> None:
    kb = make_kb(
        tmp_path,
        {"KB-901_退款政策.md": DOC_REFUND, "KB-902_排班规则.md": DOC_SHIFT},
    )
    before = content_key(kb)
    (kb / "KB-902_排班规则.md").unlink()
    assert content_key(kb) != before


def test_key_changes_when_content_edited_without_renaming(tmp_path: Path) -> None:
    """文件数量不变、文件名不变，只改正文，键也必须变。"""
    kb = make_kb(
        tmp_path,
        {"KB-901_退款政策.md": DOC_REFUND, "KB-902_排班规则.md": DOC_SHIFT},
    )
    before = content_key(kb)
    (kb / "KB-901_退款政策.md").write_text(
        DOC_REFUND.replace("24 小时", "48 小时"), encoding="utf-8"
    )
    assert content_key(kb) != before


def test_key_is_stable_when_nothing_changes(tmp_path: Path) -> None:
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    assert content_key(kb) == content_key(kb)


def test_key_ignores_directory_location(tmp_path: Path) -> None:
    """键里只放相对路径：同一个知识库换目录存放，键不该变。"""
    left = make_kb(tmp_path / "a", {"KB-901_退款政策.md": DOC_REFUND})
    right = make_kb(tmp_path / "b", {"KB-901_退款政策.md": DOC_REFUND})
    assert content_key(left) == content_key(right)


def test_load_index_does_not_reuse_stale_cache_after_kb_changes(tmp_path: Path) -> None:
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    cache = tmp_path / ".cache" / "index.json"

    first = load_index(kb, cache)
    assert "KB-901" in first.docs_meta
    assert "KB-903" not in first.docs_meta

    (kb / "KB-903_投诉处理.md").write_text(DOC_COMPLAINT, encoding="utf-8")

    second = load_index(kb, cache)
    assert "KB-903" in second.docs_meta, "知识库新增了文档，索引却还在用旧缓存"
    assert "投诉" in second.texts["KB-903"]


def test_load_index_picks_up_edited_text(tmp_path: Path) -> None:
    """同一篇文档改了字，缓存里的旧正文不能被继续当作事实依据。"""
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    cache = tmp_path / ".cache" / "index.json"
    load_index(kb, cache)

    (kb / "KB-901_退款政策.md").write_text(
        DOC_REFUND.replace("24 小时", "72 小时"), encoding="utf-8"
    )

    again = load_index(kb, cache)
    assert "72 小时" in again.texts["KB-901"]
    assert "24 小时" not in again.texts["KB-901"]


def test_rebuild_command_forces_full_rebuild(tmp_path: Path, monkeypatch) -> None:
    """`python -m kbqa.rebuild` 的名字承诺了重建，就必须显式忽略缓存。"""
    from kbqa import rebuild as rebuild_module

    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    seen: dict[str, bool] = {}

    class FakeIndex:
        docs_meta: dict = {}
        chunks: list = []
        key = "0" * 64
        warnings: list = []

    class FakeReport:
        def as_dict(self) -> dict:
            return {}

    def fake_load_index(kb_dir, path, rebuild: bool = False):
        seen["rebuild"] = rebuild
        return FakeIndex()

    settings = SimpleNamespace(
        data_dir=tmp_path / "data",
        kb_dir=kb,
        source_db=tmp_path / "data" / "pos.db",
        clean_db=tmp_path / "var" / "clean.db",
        index_path=tmp_path / ".cache" / "index.json",
    )
    monkeypatch.setattr(rebuild_module, "load_settings", lambda: settings)
    monkeypatch.setattr(
        rebuild_module, "build_clean_db", lambda source, target: FakeReport()
    )
    monkeypatch.setattr(rebuild_module, "load_index", fake_load_index)

    assert rebuild_module.main() == 0
    assert seen.get("rebuild") is True, "rebuild 命令没有要求忽略缓存"


def test_key_changes_when_document_of_new_format_added(tmp_path: Path) -> None:
    """换成 .txt 或 .html 格式新增文档，同样要让缓存失效。"""
    kb = make_kb(tmp_path, {"KB-901_退款政策.md": DOC_REFUND})
    before = content_key(kb)
    (kb / "KB-903_投诉处理.txt").write_text(DOC_COMPLAINT, encoding="utf-8")
    after_txt = content_key(kb)
    assert after_txt != before

    (kb / "KB-904_常见问题FAQ.html").write_text(
        "<html><head><title>FAQ</title></head><body><p>怎么开发票</p></body></html>",
        encoding="utf-8",
    )
    assert content_key(kb) != after_txt
