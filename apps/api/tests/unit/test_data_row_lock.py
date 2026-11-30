"""数据页行锁：知识库资料、切片、图不能在这里增删。

单独运行：python tests/unit/test_data_row_lock.py
pytest 运行：python -m pytest tests/unit/test_data_row_lock.py -q
"""

from __future__ import annotations

import sys
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.data.tables import row_lock_message  # noqa: E402


def test_kb_material_tables_are_locked():
    assert "知识库" in row_lock_message("kb_documents")
    assert row_lock_message("kb_chunks")
    assert row_lock_message("kb_assets")


def test_other_tables_stay_open():
    assert row_lock_message("portal_links") == ""
    assert row_lock_message("kb_libraries") == ""
    assert row_lock_message("drive_orders") == ""


def _main() -> int:
    failures = 0
    for name, func in list(globals().items()):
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
