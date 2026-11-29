"""换根目录时搬本地库的纯文件测试。不依赖网络。

单独运行：python tests/unit/test_generated_move.py
pytest 运行：python -m pytest tests/unit/test_generated_move.py -q
"""

from __future__ import annotations

import sqlite3
import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.core.generated import _move_sqlite, _sqlite_ok  # noqa: E402


def _make_db(path: Path, value: str) -> None:
    conn = sqlite3.connect(str(path))
    try:
        conn.execute("CREATE TABLE t (v TEXT)")
        conn.execute("INSERT INTO t VALUES (?)", (value,))
        conn.commit()
    finally:
        conn.close()


def _value(path: Path) -> str:
    conn = sqlite3.connect(str(path))
    try:
        return str(conn.execute("SELECT v FROM t").fetchone()[0])
    finally:
        conn.close()


def test_copy_keeps_source_and_target_readable():
    with tempfile.TemporaryDirectory() as folder:
        old = Path(folder) / "old"
        new = Path(folder) / "new"
        old.mkdir()
        new.mkdir()
        _make_db(old / "bruceware.db", "旧数据")
        src = _move_sqlite(old, new)
        assert src == old / "bruceware.db"
        assert (old / "bruceware.db").is_file()
        assert _value(new / "bruceware.db") == "旧数据"
        assert _sqlite_ok(new / "bruceware.db")
        assert not (new / "bruceware.db.moving").exists()


def test_refuses_non_empty_target_without_deleting_source():
    with tempfile.TemporaryDirectory() as folder:
        old = Path(folder) / "old"
        new = Path(folder) / "new"
        old.mkdir()
        new.mkdir()
        _make_db(old / "bruceware.db", "旧数据")
        _make_db(new / "bruceware.db", "目标已有数据")
        try:
            _move_sqlite(old, new)
        except ValueError:
            pass
        else:
            raise AssertionError("目标已有非空库时应该拒绝")
        assert (old / "bruceware.db").is_file()
        assert _value(old / "bruceware.db") == "旧数据"
        assert _value(new / "bruceware.db") == "目标已有数据"


def test_no_source_is_noop():
    with tempfile.TemporaryDirectory() as folder:
        old = Path(folder) / "old"
        new = Path(folder) / "new"
        old.mkdir()
        new.mkdir()
        assert _move_sqlite(old, new) is None
        assert not (new / "bruceware.db").exists()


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
