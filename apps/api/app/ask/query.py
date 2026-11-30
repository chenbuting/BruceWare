"""把一句人话变成查询，查完再用一句话回答。只读当前连接，用完恢复成可写。"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import text
from sqlalchemy.engine import Engine
from sqlalchemy.sql.schema import Table

from app.ask.guard import check_select, extract_sql
from app.core.ai import chat_complete
from app.data.tables import is_user_sheet

# 页面上最多看这么多行，避免一次把整表拉出来。
_MAX_ROWS = 100


def answer_question(engine: Engine, table: Table, question: str, complete=chat_complete) -> dict:
    """问一张自己的表。返回人话、实际用的查询和结果行。"""

    if not is_user_sheet(table.name):
        raise ValueError("只能问你自己新建的表。")
    raw = complete(_sql_messages(table, question, engine.dialect.name), timeout=60)
    sql = check_select(extract_sql(raw), table.name)
    columns, rows, truncated = run_select(engine, sql, table.name)
    if not rows:
        answer = "没查到。"
    else:
        try:
            answer = complete(_answer_messages(question, columns, rows), timeout=60).strip()
        except ValueError:
            answer = f"查到 {len(rows)} 行。"
        if not answer:
            answer = f"查到 {len(rows)} 行。"
    if truncated:
        answer = f"{answer} 结果较多，这里只显示前 {_MAX_ROWS} 行。"
    return {"answer": answer, "sql": sql, "columns": columns, "rows": rows, "truncated": truncated}


def run_select(engine: Engine, sql: str, table_name: str) -> tuple[list[str], list[dict], bool]:
    """执行已经检查过的查询。连接用完会恢复，避免别的模块也不能写入。"""

    checked = check_select(sql, table_name)
    wrapped = f"SELECT * FROM ({checked}) AS ask_rows LIMIT {_MAX_ROWS}"
    columns, raw_rows = _execute_readonly(engine, wrapped)
    rows = []
    for raw in raw_rows:
        item = {}
        for key, value in zip(columns, raw):
            item[key] = _plain(value)
        rows.append(item)
    return columns, rows, len(rows) >= _MAX_ROWS


def _execute_readonly(engine: Engine, sql: str) -> tuple[list[str], list]:
    """在只读状态下执行。失败只告诉用户换个说法，不把数据库错误原样抛出去。"""

    dialect = engine.dialect.name
    with engine.connect() as conn:
        try:
            _set_readonly(conn, dialect)
            result = conn.execute(text(sql))
            columns = list(result.keys())
            return columns, result.fetchall()
        except ValueError:
            raise
        except Exception as exc:
            raise ValueError("没有查成。请换个说法，只问这一张表里的内容。") from exc
        finally:
            _clear_readonly(conn, dialect)


def _set_readonly(conn, dialect: str) -> None:
    """让这条连接暂时不能写入。"""

    if dialect == "sqlite":
        conn.exec_driver_sql("PRAGMA query_only = ON")
    elif dialect == "postgresql":
        conn.exec_driver_sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY")
    elif dialect in {"mysql", "mariadb"}:
        conn.exec_driver_sql("SET SESSION TRANSACTION READ ONLY")


def _clear_readonly(conn, dialect: str) -> None:
    """回滚这次查询，并把连接改回可写。恢复失败就作废这条连接。"""

    try:
        conn.rollback()
        if dialect == "sqlite":
            conn.exec_driver_sql("PRAGMA query_only = OFF")
            conn.rollback()
        elif dialect == "postgresql":
            conn.exec_driver_sql("SET SESSION CHARACTERISTICS AS TRANSACTION READ WRITE")
            conn.rollback()
        elif dialect in {"mysql", "mariadb"}:
            conn.exec_driver_sql("SET SESSION TRANSACTION READ WRITE")
            conn.rollback()
    except Exception:
        conn.invalidate()


def _sql_messages(table: Table, question: str, dialect: str) -> list[dict]:
    """告诉 AI 只能写一句查询，以及这张表有哪些字段。"""

    mark = "`" if dialect == "mysql" else '"'
    columns = "\n".join(f"- {mark}{col.name}{mark} {col.type}" for col in table.columns)
    system = (
        "你只写一条 SELECT，不要解释，不要写分号。\n"
        f"数据库是 {dialect}。\n"
        f"只能查询表 {mark}{table.name}{mark}。不要用 WITH，不要查别的表。\n"
        "不要删除、修改或建表。字段名请加上引号。\n"
        f"字段：\n{columns}"
    )
    return [{"role": "system", "content": system}, {"role": "user", "content": question}]


def _answer_messages(question: str, columns: list[str], rows: list[dict]) -> list[dict]:
    """把查到的行交给 AI，让它用一句中文回答，不能编造。"""

    lines = [", ".join(columns)]
    for row in rows[:30]:
        cells = []
        for name in columns:
            text_value = "" if row.get(name) is None else str(row.get(name))
            if len(text_value) > 80:
                text_value = text_value[:80] + "…"
            cells.append(text_value)
        lines.append(", ".join(cells))
    preview = "\n".join(lines)
    system = "根据查询结果用一两句中文回答。不要编造结果里没有的数字。不要写出 SQL。"
    user = f"问题：{question}\n结果：\n{preview}"
    return [{"role": "system", "content": system}, {"role": "user", "content": user}]


def _plain(value):
    """把日期和二进制收成页面能显示的值。长文字截断。"""

    if value is None:
        return None
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ")
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value
    text_value = str(value)
    if len(text_value) > 500:
        return text_value[:500] + "…"
    return text_value
