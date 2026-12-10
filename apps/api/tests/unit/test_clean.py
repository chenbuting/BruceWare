"""清洗测试。只核对现在的做法，不改清洗本身。

单独运行：python tests/unit/test_clean.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.clean import clean_document, clean_text  # noqa: E402


def test_clean_text_collapses_to_one_line():
    """收成一行是 clean_text。多空白和换行都变成一个空格。"""

    assert clean_text("甲  \n乙\n丙") == "甲 乙 丙"


def test_clean_document_keeps_line_breaks_until_collapse_is_checked():
    """不勾「收成一行」时换行还在。勾上才收成一行。"""

    kept, _scores = clean_document("甲  \n乙\n丙", [])
    assert kept == "甲  \n乙\n丙"
    flat, _scores = clean_document("甲  \n乙\n丙", ["collapse"])
    assert flat == "甲 乙 丙"


def test_clean_document_checks_match_the_page():
    """页面上的 7 个勾选。各测一条，名字和页面一致。"""

    blank, _scores = clean_document("甲\n\n乙", ["blank"])
    assert blank == "甲\n乙"
    deduped, _scores = clean_document("甲\n乙\n甲\n丙", ["dedupe"])
    assert deduped == "甲\n乙\n丙"
    half, _scores = clean_document("１２３", ["half"])
    assert half == "123"
    punct, _scores = clean_document("你好,世界", ["punct"])
    assert punct == "你好，世界"
    no_page, _scores = clean_document("甲\n第 1 页\n乙", ["page"])
    assert no_page == "甲\n乙"
    masked, _scores = clean_document("电话13812345678", ["mask"])
    assert masked == "电话138****5678"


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
