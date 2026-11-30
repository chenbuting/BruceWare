"""数据页导入导出：Excel 和 SQL 往返，锁住的表不能导入。

单独运行：python tests/unit/test_data_io.py
pytest 运行：python -m pytest tests/unit/test_data_io.py -q
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import create_engine, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.data.io import create_sheet_from_file, export_sql, export_xlsx, import_rows, read_sql_inserts, read_table_file  # noqa: E402
from app.data.tables import create_user_sheet, drop_user_sheet, load_table  # noqa: E402


def test_export_then_import_appends():
    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'io.db').as_posix()}")
    db = Session(engine)
    try:
        name = create_user_sheet(engine, "客户", [{"name": "姓名", "type": "text"}])
        table = load_table(engine, name)
        assert table is not None
        blob = export_xlsx(db, table)
        rows = read_table_file("客户.xlsx", blob)
        rows.append({"姓名": "小满"})
        count = import_rows(db, table, rows)
        assert count == 1
        saved = db.execute(select(table)).all()
        assert saved[0]._mapping["姓名"] == "小满"
    finally:
        db.close()
        engine.dispose()
        folder.cleanup()


def test_export_sql_then_import_appends():
    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'sql.db').as_posix()}")
    db = Session(engine)
    try:
        name = create_user_sheet(engine, "客户", [{"name": "姓名", "type": "text"}])
        table = load_table(engine, name)
        assert table is not None
        count = import_rows(db, table, [{"姓名": "小'满"}])
        assert count == 1
        blob = export_sql(db, table)
        text = blob.decode("utf-8")
        assert "INSERT INTO" in text
        assert "小''满" in text
        rows = read_sql_inserts(blob, name)
        again = import_rows(db, table, rows)
        assert again == 1
        saved = db.execute(select(table)).all()
        assert [row._mapping["姓名"] for row in saved] == ["小'满", "小'满"]
    finally:
        db.close()
        engine.dispose()
        folder.cleanup()


def test_sql_rejects_other_statements():
    try:
        read_sql_inserts("DELETE FROM sheet_客户;".encode("utf-8"), "sheet_客户")
    except ValueError as exc:
        assert "INSERT" in str(exc)
    else:
        raise AssertionError("删除语句应该被拒绝")
    try:
        read_sql_inserts("INSERT INTO sheet_别的 (姓名) VALUES ('小满');".encode("utf-8"), "sheet_客户")
    except ValueError as exc:
        assert "sheet_别的" in str(exc)
    else:
        raise AssertionError("别的表应该被拒绝")
    rows = read_table_file(
        "客户.sql",
        "INSERT INTO \"sheet_客户\" (\"姓名\") VALUES ('甲'), ('乙');".encode("utf-8"),
        "sheet_客户",
    )
    assert [row["姓名"] for row in rows] == ["甲", "乙"]


def test_create_sheet_uses_excel_headers():
    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'head.db').as_posix()}")
    db = Session(engine)
    try:
        csv_text = "客户名称,单价(元)\n小满,12.5\n"
        name, count = create_sheet_from_file(engine, "报价", "报价.csv", csv_text.encode("utf-8"))
        assert count == 1
        table = load_table(engine, name)
        assert table is not None
        assert [col.name for col in table.columns if col.name != "id"] == ["客户名称", "单价(元)"]
        saved = db.execute(select(table)).one()
        assert saved._mapping["客户名称"] == "小满"
        drop_user_sheet(engine, name)
    finally:
        db.close()
        engine.dispose()
        folder.cleanup()


def test_create_sheet_from_csv_imports_rows():
    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'new.db').as_posix()}")
    db = Session(engine)
    try:
        csv_text = "姓名,年龄,id\n小满,18,9\n"
        name, count = create_sheet_from_file(engine, "客户", "客户.csv", csv_text.encode("utf-8"))
        assert name == "sheet_客户"
        assert count == 1
        table = load_table(engine, name)
        assert table is not None
        kinds = {col.name: type(col.type).__name__ for col in table.columns}
        assert kinds["姓名"] == "VARCHAR"
        assert kinds["年龄"] == "INTEGER"
        assert "id" in kinds
        saved = db.execute(select(table)).all()
        assert saved[0]._mapping["姓名"] == "小满"
        assert saved[0]._mapping["年龄"] == 18
        assert saved[0]._mapping["id"] != 9
        drop_user_sheet(engine, name)
    finally:
        db.close()
        engine.dispose()
        folder.cleanup()


def test_system_table_rejects_import():
    for name in ("kb_documents", "drive_orders"):
        try:
            import_rows(None, type("T", (), {"name": name, "columns": []})(), [])
        except ValueError as exc:
            assert "只能导出" in str(exc)
            continue
        raise AssertionError(f"{name} 应该拒绝导入")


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
