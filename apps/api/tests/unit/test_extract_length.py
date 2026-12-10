"""抽出正文时，截断前的字数要单独记下。

单独运行：python tests/unit/test_extract_length.py
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.kb.extract import extract_search_text  # noqa: E402


def test_original_length_is_before_cut_and_collapse():
    """字数在截断和收空白之前。返回的正文已经变短。"""

    raw = ("甲乙  " * 40).encode("utf-8")
    full = len("甲乙  " * 40)
    stats: dict = {}
    text = extract_search_text("a.txt", raw, text_limit=20, stats=stats)
    assert stats["original"] == full
    assert len(text) <= 20
    assert stats["original"] > len(text)

    preview: dict = {}
    shown = extract_search_text("a.txt", raw, collapse=False, text_limit=20, stats=preview)
    assert preview["original"] == full
    assert len(shown) == 20


def test_sheet_limit_cuts_a_small_table():
    """表格只用两行，字数上限单独设小，避免先被行数卡住。"""

    cell = "甲" * 80
    raw = f"名称,金额\n合同,{cell}\n".encode("utf-8")
    stats: dict = {}
    text = extract_search_text("a.csv", raw, sheet_limit=20, sheet_rows=10, stats=stats)
    assert stats["original"] > 20
    assert len(text) <= 20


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
