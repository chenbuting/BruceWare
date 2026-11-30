"""问数只允许查询自己的表，查完连接仍可写入。

单独运行：python tests/unit/test_ask_guard.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import create_engine, insert, select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.ask.guard import check_select, extract_sql  # noqa: E402
from app.ask.query import answer_question, run_select  # noqa: E402
from app.data.tables import create_user_sheet, load_table  # noqa: E402


def _sheet():
    folder = tempfile.TemporaryDirectory()
    # 整个测试共用一条连接，才能确认查完之后写入没有被只读状态卡住。
    engine = create_engine(
        f"sqlite:///{(Path(folder.name) / 'ask.db').as_posix()}",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    name = create_user_sheet(engine, "客户", [{"name": "姓名", "type": "text"}])
    table = load_table(engine, name)
    assert table is not None
    db = Session(engine)
    db.execute(insert(table).values(**{"姓名": "小满"}))
    db.commit()
    db.close()
    return folder, engine, table, name


def _close(folder, engine) -> None:
    engine.dispose()
    folder.cleanup()


def test_guard_rejects_writes_and_other_tables():
    bad = [
        "DELETE FROM sheet_客户",
        "UPDATE sheet_客户 SET 姓名 = 'a'",
        "DROP TABLE sheet_客户",
        "SELECT * FROM kb_documents",
        "SELECT * FROM sheet_客户; DELETE FROM sheet_客户",
        "SELECT * FROM sheet_客户 INTO OUTFILE 'a'",
        "SELECT load_extension('x') FROM sheet_客户",
        "WITH t AS (SELECT * FROM kb_documents) SELECT * FROM sheet_客户",
        "SELECT * FROM sheet_客户 JOIN kb_chunks",
        "SELECT * FROM main.sheet_客户",
    ]
    for sql in bad:
        try:
            check_select(sql, "sheet_客户")
        except ValueError:
            continue
        raise AssertionError(sql)
    ok_sql = check_select(
        'SELECT a."姓名" FROM "sheet_客户" a JOIN "sheet_订单" b ON a."姓名" = b."姓名"',
        {"sheet_客户", "sheet_订单"},
    )
    assert "JOIN" in ok_sql
    try:
        check_select('SELECT * FROM "kb_documents"', {"sheet_客户", "sheet_订单"})
    except ValueError as exc:
        assert "自己新建" in str(exc)
    else:
        raise AssertionError("系统表应该被拒绝")
    assert extract_sql("说明如下：\n```sql\nSELECT 姓名 FROM sheet_客户;\n```") == "SELECT 姓名 FROM sheet_客户"


def test_select_then_connection_still_writable():
    folder, engine, table, name = _sheet()
    db = Session(engine)
    try:
        columns, rows, truncated = run_select(engine, f'SELECT "姓名" FROM "{name}"', name)
        assert columns == ["姓名"]
        assert rows == [{"姓名": "小满"}]
        assert truncated is False
        try:
            run_select(engine, f'DELETE FROM "{name}"', name)
        except ValueError as exc:
            assert "不能" in str(exc) or "只允许" in str(exc)
        else:
            raise AssertionError("删除语句应该被拒绝")
        db.execute(insert(table).values(**{"姓名": "后又"}))
        db.commit()
        saved = db.execute(select(table)).all()
        assert [row._mapping["姓名"] for row in saved] == ["小满", "后又"]
    finally:
        db.close()
        _close(folder, engine)


def test_answer_uses_only_checked_sql():
    folder, engine, table, name = _sheet()
    calls = {"n": 0}

    def complete(messages, timeout=90):
        calls["n"] += 1
        if calls["n"] == 1:
            return f'SELECT "姓名" FROM "{name}" WHERE "姓名" = \'小满\''
        assert "小满" in messages[-1]["content"]
        return "有 1 个叫小满的。"

    try:
        result = answer_question(engine, table, "叫小满的有几个", complete)
        assert result["answer"] == "有 1 个叫小满的。"
        assert result["rows"] == [{"姓名": "小满"}]
        assert "SELECT" in result["sql"]
    finally:
        _close(folder, engine)


def test_sql_prompt_uses_real_status_words():
    """写查询前能看到状态原词，密码内容不会送出去。"""

    folder = tempfile.TemporaryDirectory()
    engine = create_engine(f"sqlite:///{(Path(folder.name) / 'ask.db').as_posix()}")
    name = create_user_sheet(
        engine,
        "网站",
        [{"name": "平台状态", "type": "text"}, {"name": "登录密码", "type": "text"}],
    )
    table = load_table(engine, name)
    db = Session(engine)
    db.execute(insert(table).values(**{"平台状态": "启用", "登录密码": "不要出现"}))
    db.execute(insert(table).values(**{"平台状态": "停用", "登录密码": "不要出现"}))
    db.commit()
    db.close()
    seen = {}

    def complete(messages, timeout=90):
        # 第二次是根据结果写回答，这里只留下写查询时的提示。
        if "prompt" not in seen:
            seen["prompt"] = messages[0]["content"]
            return f'SELECT COUNT(*) FROM "{name}" WHERE "平台状态" = \'启用\''
        return "有一些网站是启用的。"

    try:
        result = answer_question(engine, table, "有多少个是正常的", complete)
        prompt = seen["prompt"]
        assert "（全部）：启用、停用" in prompt or "（全部）：停用、启用" in prompt
        assert "不要出现" not in prompt
        assert "启用" in result["sql"]
    finally:
        _close(folder, engine)


def test_system_table_does_not_call_ai():
    def complete(messages, timeout=90):
        raise AssertionError("系统表不应该去问 AI")

    try:
        answer_question(None, type("T", (), {"name": "kb_documents", "columns": []})(), "有几份", complete)
    except ValueError as exc:
        assert "自己新建" in str(exc)
        return
    raise AssertionError("系统表应该直接拒绝")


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
