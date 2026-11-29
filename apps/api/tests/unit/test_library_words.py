"""库规则里的说法对照：不写死行业词。

单独运行：python tests/unit/test_library_words.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.policy import aliases_from_text, aliases_to_text, split_words_from_text  # noqa: E402
from app.kb.search import alias_needles, expand_question  # noqa: E402


def test_aliases_roundtrip():
    items = aliases_from_text("3C=强制性产品认证，CCC\n合同=协议")
    assert items[0]["word"] == "3C"
    assert "强制性产品认证" in items[0]["means"]
    assert "CCC" in items[0]["means"]
    text = aliases_to_text(items)
    assert "3C=" in text
    assert split_words_from_text("封面\n另一份，封底") == ["封面", "另一份", "封底"]


def test_loose_pages_keep_whole_report_but_not_mixed_file():
    from types import SimpleNamespace

    from app.kb.router import _loose_pages

    def page(text: str):
        return SimpleNamespace(alt_text="", ocr_text=text)

    report = [page("检测报告 封面"), page("第2页 试验数据"), page("第3页 结论")]
    whole, note = _loose_pages("检测报告", report, "检测报告.docx", None)
    assert whole == report
    assert "整份" in note

    mixed = [page("3C 证书 CCC"), page("高新技术企业证书"), page("ISO 证书")]
    picked, note = _loose_pages("3C证书", mixed, "资质文件.docx", None)
    assert picked == [mixed[0]]
    assert "只留下" in note
    named_only, named_note = _loose_pages("ZC-YJV22检测报告", report, "检测报告.docx", None)
    assert named_only != report
    assert "整份" not in named_note
    every = [page("证书甲"), page("证书乙"), page("证书丙"), page("证书丁")]
    none_picked, none_note = _loose_pages("3C证书", every, "资质文件.docx", None)
    assert none_picked == []
    assert "分不出" in none_note


def test_picked_asset_ids_empty_means_all():
    from app.kb.router import _picked_asset_ids

    assert _picked_asset_ids("") is None
    assert _picked_asset_ids("12, 34") == [12, 34]
    assert _picked_asset_ids("abc") == []


def test_material_preview_uses_matching_line():
    from types import SimpleNamespace

    from app.kb.router import _material_preview

    pages = [
        SimpleNamespace(alt_text="", ocr_text="高新技术企业证书"),
        SimpleNamespace(alt_text="", ocr_text="3C 证书 编号 ABC123"),
    ]
    text = _material_preview("3C证书", pages, None)
    assert "3C" in text
    assert len(text) <= 80


def test_page_ids_use_shape_not_fixed_words():
    from app.kb.router import _page_ids

    text = "证书号 ABC12345\n报告编号：ZX-1001"
    plain = _page_ids(text)
    assert "abc12345" not in plain
    assert "zx-1001" in plain or "zx1001" in plain
    labeled = _page_ids(text, ["证书号"])
    assert "abc12345" in labeled


def test_alias_needles_need_config():
    assert alias_needles("有没有 3C") == []
    aliases = aliases_from_text("3C=强制性产品认证，CCC")
    extra = alias_needles("有没有 3C", aliases)
    assert "强制性产品认证" in extra
    expanded = expand_question("有没有 3C", aliases)
    assert "强制性产品认证" in expanded
    assert expand_question("普通问题", aliases) == "普通问题"


def _main() -> int:
    failures = 0
    for name, func in sorted(globals().items()):
        if not name.startswith("test_") or not callable(func):
            continue
        try:
            func()
            print(f"ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
