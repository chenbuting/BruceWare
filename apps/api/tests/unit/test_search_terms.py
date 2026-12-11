"""检索词顺序、补资料用词的测试。不依赖数据库。

单独运行：python tests/unit/test_search_terms.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.search import _term_in_blob, focus_terms, search_terms  # noqa: E402

_LONG = "我们公司去年在上海和北京做的三个市政道路工程项目，投标保证金和履约保证金的退还比例分别是多少"


def test_long_question_keeps_short_terms_in_a_fixed_order():
    """长问句每次留下的 24 个词相同，整段问话不占名额。"""

    first = search_terms(_LONG)
    assert first == search_terms(_LONG)
    assert len(first) == 24
    assert all(len(item) == 2 for item in first)
    assert "我们公司去年在上海和北京做的三个市政道路工程项目" not in first


def test_sort_key_is_pinned():
    """钉的是排序规则：先短后长，一样长再按文字排。不是在测每次运行都一样。"""

    assert search_terms("履约保证金和质保期分别是多少") == [
        "保期",
        "保证",
        "分别",
        "别是",
        "和质",
        "多少",
        "履约",
        "是多",
        "期分",
        "约保",
        "证金",
        "质保",
        "金和",
        "履约保证金和质保期分别是多少",
    ]


def test_short_question_keeps_every_term():
    """不超过 24 个词时，一个都不丢，只是顺序固定。"""

    terms = search_terms("履约保证金")
    assert terms == search_terms("履约保证金")
    assert "履约保证金" in terms
    assert len(terms) < 24


def test_whole_term_must_appear():
    """只碰上其中三个字不算盖住。整词在才算。"""

    assert _term_in_blob("联合体", "联合体 V 联系人")
    assert not _term_in_blob("联合体投", "联合体 V 联系人")
    assert _term_in_blob("联合体投", "7、联合体投标")
    assert _term_in_blob("联合体投标", "7、联合体投标")


def test_focus_terms_keeps_words_from_the_tail():
    """问句后面的词也留下，不再只留开头 16 个。"""

    question = "安徽金鸿关于下面的资质符合吗。本次采购不接受联合体投标。"
    terms = focus_terms(question)
    assert len(terms) > 16
    assert "联合体投" in terms
    assert terms == focus_terms(question)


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
