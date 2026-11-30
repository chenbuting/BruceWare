"""自己新建的表：能建、能加列，不能误删知识库的表。

单独运行：python tests/unit/test_user_sheet.py
pytest 运行：python -m pytest tests/unit/test_user_sheet.py -q
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import create_engine  # noqa: E402

from app.data.tables import (  # noqa: E402
    add_sheet_column,
    create_user_sheet,
    describe_table,
    drop_user_sheet,
    list_table_names,
    load_table,
)


def test_create_sheet_and_add_column():
    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'sheet.db').as_posix()}")
    try:
        name = create_user_sheet(engine, "客户", [{"name": "姓名", "type": "text"}, {"name": "金额", "type": "number"}])
        assert name == "sheet_客户"
        assert name in list_table_names(engine)
        info = describe_table(load_table(engine, name))
        assert info["label"] == "客户"
        add_sheet_column(engine, name, "电话", "text")
        fresh = load_table(engine, name)
        assert fresh is not None
        assert "电话" in {col.name for col in fresh.columns}
        drop_user_sheet(engine, name)
        assert name not in list_table_names(engine)
    finally:
        engine.dispose()
        folder.cleanup()


def test_cannot_drop_other_table():
    try:
        drop_user_sheet(create_engine("sqlite://"), "kb_documents")
    except ValueError as exc:
        assert "自己新建" in str(exc)
        return
    raise AssertionError("应该拒绝删除知识库的表")


def _main() -> int:
    failures = 0
    for name, func in list(globals().items()):
        if not name.startswith("test_") or not callable(func):
            continue
        try:
            func()
            print(f"ok   {name}")
        except Exception as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
