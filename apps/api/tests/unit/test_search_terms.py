"""检索词顺序测试。不依赖数据库。

单独运行：python tests/unit/test_search_terms.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.search import search_terms  # noqa: E402

_LONG = "我们公司去年在上海和北京做的三个市政道路工程项目，投标保证金和履约保证金的退还比例分别是多少"


def test_long_question_keeps_short_terms_in_a_fixed_order():
    """长问句每次留下的 24 个词相同，整段问话不占名额。"""

    first = search_terms(_LONG)
    assert first == search_terms(_LONG)
    assert len(first) == 24
    assert all(len(item) == 2 for item in first)
    assert "我们公司去年在上海和北京做的三个市政道路工程项目" not in first


def test_short_question_keeps_every_term():
    """不超过 24 个词时，一个都不丢，只是顺序固定。"""

    terms = search_terms("履约保证金")
    assert terms == search_terms("履约保证金")
    assert "履约保证金" in terms
    assert len(terms) < 24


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
