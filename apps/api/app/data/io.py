"""数据页导入导出。只读写当前这一张表，不改其他模块自己的页面。"""

from __future__ import annotations

import csv
import io
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from sqlalchemy import insert, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.schema import Table

from app.data.tables import create_user_sheet, drop_user_sheet, import_block_message, load_table, primary_column, writable_values

# 一次最多这么多行，避免一个大文件把库灌满。
_MAX_ROWS = 5000


def _export_columns(table: Table) -> list:
    """导出时跳过向量列，那一列又长又不是给人看的。"""

    return [col for col in table.columns if col.name != "embedding"]


def _export_rows(db: Session, table: Table, cols: list):
    """按主键从小到大读出要导出的行。"""

    stmt = select(table)
    pk = primary_column(table)
    if pk is not None:
        stmt = stmt.order_by(pk.asc())
    return db.execute(stmt).all(), cols


def _plain_cell(value):
    """把日期、二进制收成能写进文件的普通值。"""

    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ")
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return value


def export_xlsx(db: Session, table: Table) -> bytes:
    """把整张表导出成 Excel。第一行是字段英文名，方便再导回来。"""

    cols = _export_columns(table)
    rows, cols = _export_rows(db, table, cols)
    book = Workbook()
    sheet = book.active
    sheet.title = "data"
    sheet.append([col.name for col in cols])
    for row in rows:
        mapping = row._mapping
        values = []
        for col in cols:
            value = _plain_cell(mapping[col.name])
            values.append("" if value is None else value)
        sheet.append(values)
    buf = io.BytesIO()
    book.save(buf)
    return buf.getvalue()


def _sql_literal(value) -> str:
    """把一个单元格写成 SQL 字面量。文本里的单引号要写成两个。"""

    value = _plain_cell(value)
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, float):
        return repr(value)
    text = str(value).replace("'", "''")
    return f"'{text}'"


def export_sql(db: Session, table: Table) -> bytes:
    """把整张表导出成 INSERT 语句。再导入时只追加，不覆盖原来的行。"""

    cols = _export_columns(table)
    rows, cols = _export_rows(db, table, cols)
    quote = db.get_bind().dialect.identifier_preparer.quote
    table_sql = quote(table.name)
    col_sql = ", ".join(quote(col.name) for col in cols)
    lines = [
        f"-- {table.name}",
        "-- 下面是 INSERT 语句。导入时追加到当前这张表，不覆盖原来的行。",
    ]
    for row in rows:
        mapping = row._mapping
        values = ", ".join(_sql_literal(mapping[col.name]) for col in cols)
        lines.append(f"INSERT INTO {table_sql} ({col_sql}) VALUES ({values});")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _decode_csv(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("这个 CSV 的编码认不出来。请用 Excel 另存为 xlsx，或存成 UTF-8。")


def _skip_sql(text: str, index: int) -> int:
    """跳过空白和注释，返回下一个有效字符的位置。"""

    length = len(text)
    while index < length:
        if text.startswith("--", index):
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("SQL 注释没有结束")
            index = end + 2
            continue
        if text[index].isspace():
            index += 1
            continue
        break
    return index


def _split_sql(text: str) -> list[str]:
    """按分号拆语句。引号里的分号不当成结束。"""

    parts: list[str] = []
    buf: list[str] = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        if not in_string and text.startswith("--", index):
            newline = text.find("\n", index)
            index = length if newline < 0 else newline + 1
            continue
        if not in_string and text.startswith("/*", index):
            end = text.find("*/", index + 2)
            if end < 0:
                raise ValueError("SQL 注释没有结束")
            index = end + 2
            continue
        char = text[index]
        if in_string:
            buf.append(char)
            if char == "\\" and index + 1 < length:
                buf.append(text[index + 1])
                index += 2
                continue
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    buf.append("'")
                    index += 2
                    continue
                in_string = False
            index += 1
            continue
        if char == "'":
            in_string = True
            buf.append(char)
            index += 1
            continue
        if char == ";":
            parts.append("".join(buf))
            buf = []
            index += 1
            continue
        buf.append(char)
        index += 1
    tail = "".join(buf).strip()
    if tail:
        parts.append(tail)
    return parts


def _mask_sql_strings(text: str) -> str:
    """把引号里的内容换成空格，方便检查语句类型，又不会被正文干扰。"""

    out: list[str] = []
    index = 0
    length = len(text)
    in_string = False
    while index < length:
        char = text[index]
        if in_string:
            if char == "\\" and index + 1 < length:
                out.append("  ")
                index += 2
                continue
            if char == "'":
                if index + 1 < length and text[index + 1] == "'":
                    out.append("  ")
                    index += 2
                    continue
                in_string = False
            out.append(" ")
            index += 1
            continue
        if char == "'":
            in_string = True
        out.append(char)
        index += 1
    return "".join(out)


def _expect_word(text: str, index: int, word: str) -> int:
    """读一个指定的英文单词，大小写不限。"""

    index = _skip_sql(text, index)
    end = index + len(word)
    if text[index:end].lower() != word:
        seen = text[index:index + 24].strip() or "结束"
        raise ValueError(f"只认 INSERT INTO 表名 (字段) VALUES (...)。这里看到的是：{seen}")
    if end < len(text) and (text[end].isalnum() or text[end] == "_"):
        raise ValueError("只认 INSERT INTO 表名 (字段) VALUES (...)")
    return end


def _read_ident(text: str, index: int) -> tuple[str, int]:
    """读表名或字段名，可以带引号，也可以是中文。"""

    index = _skip_sql(text, index)
    if index >= len(text):
        raise ValueError("SQL 没写完")
    quote = {"`": "`", '"': '"', "[": "]"}.get(text[index])
    if quote:
        index += 1
        chars: list[str] = []
        while index < len(text):
            if text[index] == quote:
                if quote != "]" and index + 1 < len(text) and text[index + 1] == quote:
                    chars.append(quote)
                    index += 2
                    continue
                return "".join(chars), index + 1
            chars.append(text[index])
            index += 1
        raise ValueError("名字的引号没有闭合")
    start = index
    while index < len(text) and (text[index].isalnum() or text[index] == "_"):
        index += 1
    if index == start:
        raise ValueError("认不出表名或字段名")
    return text[start:index], index


def _read_ident_list(text: str, index: int) -> tuple[list[str], int]:
    """读括号里的字段名。"""

    if index >= len(text) or text[index] != "(":
        raise ValueError("INSERT 要写上字段名，例如 INSERT INTO 表名 (姓名) VALUES ('小满');")
    index += 1
    names: list[str] = []
    while True:
        name, index = _read_ident(text, index)
        names.append(name)
        index = _skip_sql(text, index)
        if index < len(text) and text[index] == ",":
            index += 1
            continue
        if index < len(text) and text[index] == ")":
            return names, index + 1
        raise ValueError("字段名列表没有写完")


def _read_sql_string(text: str, index: int) -> tuple[str, int]:
    """读单引号字符串。两个单引号表示一个单引号。"""

    index += 1
    chars: list[str] = []
    length = len(text)
    while index < length:
        char = text[index]
        if char == "\\" and index + 1 < length:
            escaped = text[index + 1]
            chars.append({"n": "\n", "r": "\r", "t": "\t", "\\": "\\", "'": "'"}.get(escaped, escaped))
            index += 2
            continue
        if char == "'":
            if index + 1 < length and text[index + 1] == "'":
                chars.append("'")
                index += 2
                continue
            return "".join(chars), index + 1
        chars.append(char)
        index += 1
    raise ValueError("字符串没有结束")


def _read_sql_number(text: str, index: int) -> tuple[int | float, int]:
    """读整数或小数。"""

    start = index
    if text[index] in "+-":
        index += 1
    saw_digit = False
    while index < len(text) and text[index].isdigit():
        saw_digit = True
        index += 1
    if index < len(text) and text[index] == ".":
        index += 1
        while index < len(text) and text[index].isdigit():
            saw_digit = True
            index += 1
    if index < len(text) and text[index] in "eE":
        end = index + 1
        if end < len(text) and text[end] in "+-":
            end += 1
        if end < len(text) and text[end].isdigit():
            index = end + 1
            while index < len(text) and text[index].isdigit():
                index += 1
    if not saw_digit:
        raise ValueError("数字没写完")
    raw = text[start:index]
    if any(char in raw for char in ".eE"):
        return float(raw), index
    return int(raw), index


def _read_sql_value(text: str, index: int):
    """读一个值：字符串、数字、NULL、TRUE、FALSE。"""

    index = _skip_sql(text, index)
    if index >= len(text):
        raise ValueError("值没有写完")
    if text[index] == "'":
        return _read_sql_string(text, index)
    for word, value in (("null", None), ("true", "true"), ("false", "false")):
        end = index + len(word)
        if text[index:end].lower() == word and (end >= len(text) or not (text[end].isalnum() or text[end] == "_")):
            return value, end
    if text[index] in "+-" or text[index].isdigit():
        return _read_sql_number(text, index)
    raise ValueError("这个值认不出来。请用字符串、数字或 NULL")


def _read_value_list(text: str, index: int) -> tuple[list, int]:
    """读一组括号里的值。"""

    index = _skip_sql(text, index)
    if index >= len(text) or text[index] != "(":
        raise ValueError("VALUES 后面要有括号")
    index += 1
    values = []
    while True:
        value, index = _read_sql_value(text, index)
        values.append(value)
        index = _skip_sql(text, index)
        if index < len(text) and text[index] == ",":
            index += 1
            continue
        if index < len(text) and text[index] == ")":
            return values, index + 1
        raise ValueError("这一组值没有写完")


def _parse_insert(statement: str, table_name: str) -> tuple[str, list[dict]]:
    """只解析追加用的 INSERT。删除、修改、建表都不执行。"""

    plain = _mask_sql_strings(statement).lower()
    if " on duplicate" in plain or " on conflict" in plain or "insert or" in plain:
        raise ValueError("只追加新行，不执行会改掉原来数据的语句。")
    if not plain.strip().startswith("insert"):
        raise ValueError("只认 INSERT 语句。删除、修改、建表这些不会执行。")
    index = _expect_word(statement, 0, "insert")
    index = _skip_sql(statement, index)
    if statement[index:index + 6].lower() == "ignore":
        index += 6
    index = _expect_word(statement, index, "into")
    name, index = _read_ident(statement, index)
    index = _skip_sql(statement, index)
    if index < len(statement) and statement[index] == ".":
        name, index = _read_ident(statement, index + 1)
    if table_name and name.lower() != table_name.lower():
        raise ValueError(f"SQL 里的表是 {name}，当前是 {table_name}。请只导入当前这张表。")
    index = _skip_sql(statement, index)
    columns, index = _read_ident_list(statement, index)
    index = _expect_word(statement, index, "values")
    rows = []
    while True:
        values, index = _read_value_list(statement, index)
        if len(values) != len(columns):
            raise ValueError("字段个数和值的个数对不上")
        rows.append(dict(zip(columns, values)))
        index = _skip_sql(statement, index)
        if index < len(statement) and statement[index] == ",":
            index += 1
            continue
        break
    if _skip_sql(statement, index) < len(statement):
        raise ValueError("这句 INSERT 后面还有认不出来的内容")
    return name, rows


def read_sql_inserts(data: bytes, table_name: str) -> list[dict]:
    """读 .sql 里的 INSERT，变成和 Excel 一样的一行一个字典。表名为空时，按文件里的表来。"""

    rows: list[dict] = []
    expected = table_name
    for statement in _split_sql(_decode_csv(data)):
        if not statement.strip():
            continue
        found, parsed = _parse_insert(statement, expected)
        if not expected:
            expected = found
        rows.extend(parsed)
    if not rows:
        raise ValueError("没有读到 INSERT 语句。可以先导出 SQL，或写成 INSERT INTO 表名 (字段) VALUES ('值');")
    return rows


def read_table_file(filename: str, data: bytes, table_name: str = "") -> list[dict]:
    """读上传的 xlsx、csv 或 sql。表格文件第一行必须是字段名。"""

    name = (filename or "").lower()
    if name.endswith(".sql"):
        if not table_name:
            raise ValueError("请先选中要导入的表")
        return read_sql_inserts(data, table_name)
    if name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(_decode_csv(data)))
        rows = []
        for raw in reader:
            rows.append({str(key).strip(): value for key, value in raw.items() if key})
        return rows
    if name.endswith(".xlsx"):
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = book.active
        lines = list(sheet.iter_rows(values_only=True))
        book.close()
        if not lines:
            return []
        header = [str(item).strip() if item is not None else "" for item in lines[0]]
        rows = []
        for line in lines[1:]:
            item = {}
            for key, value in zip(header, line):
                if not key:
                    continue
                item[key] = "" if value is None else value
            rows.append(item)
        return rows
    raise ValueError("请上传 .xlsx、.csv 或 .sql")


def import_rows(db: Session, table: Table, rows: list[dict]) -> int:
    """按字段名追加行。编号自动生成，不覆盖原来的行。"""

    blocked = import_block_message(table.name)
    if blocked:
        raise ValueError(blocked)
    if len(rows) > _MAX_ROWS:
        raise ValueError(f"一次最多导入 {_MAX_ROWS} 行")
    names = {col.name for col in table.columns}
    inserted = 0
    try:
        for index, raw in enumerate(rows, start=2):
            picked = {key: raw[key] for key in raw if key in names}
            if not picked or all(str(value).strip() == "" for value in picked.values()):
                continue
            try:
                values = writable_values(table, picked, creating=True)
            except ValueError as exc:
                raise ValueError(f"第 {index} 行：{exc}") from exc
            if not values:
                continue
            db.execute(insert(table).values(**values))
            inserted += 1
        if inserted == 0:
            raise ValueError("没有导入任何行。请确认字段英文名和这张表对得上。")
        db.commit()
    except Exception:
        db.rollback()
        raise
    return inserted


def read_new_sheet_file(filename: str, data: bytes) -> tuple[list[str], list[dict]]:
    """读用来新建表的文件。返回列名和数据行。"""

    name = (filename or "").lower()
    if name.endswith(".sql"):
        rows = read_sql_inserts(data, "")
        headers: list[str] = []
        seen: set[str] = set()
        for row in rows:
            for key in row:
                if key in seen:
                    continue
                seen.add(key)
                headers.append(key)
        return headers, rows
    if name.endswith(".csv"):
        reader = csv.DictReader(io.StringIO(_decode_csv(data)))
        headers = [str(key).strip() for key in (reader.fieldnames or []) if key and str(key).strip()]
        rows = []
        for raw in reader:
            rows.append({str(key).strip(): value for key, value in raw.items() if key})
        return headers, rows
    if name.endswith(".xlsx"):
        book = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet = book.active
        lines = list(sheet.iter_rows(values_only=True))
        book.close()
        if not lines:
            return [], []
        headers = [str(item).strip() if item is not None else "" for item in lines[0]]
        headers = [item for item in headers if item]
        rows = []
        for line in lines[1:]:
            item = {}
            for key, value in zip(headers, line):
                item[key] = "" if value is None else value
            rows.append(item)
        return headers, rows
    raise ValueError("请上传 .xlsx、.csv 或 .sql")


def _filled(value) -> bool:
    """空值和空白不算有内容。"""

    return value is not None and str(value).strip() != ""


def _token(value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value).strip()


def _guess_kind(values: list) -> str:
    """按这一列的值猜一个数据库类型。猜不准就用长文字。"""

    filled = [value for value in values if _filled(value)]
    if not filled:
        return "text"
    if all(_token(value).lower() in {"true", "false", "是", "否"} for value in filled):
        return "boolean"
    if all(_looks_int(value) for value in filled):
        return "integer"
    if all(_looks_number(value) for value in filled):
        return "number"
    date_flags = [_looks_date(value) for value in filled]
    time_flags = [_looks_datetime(value) for value in filled]
    if all(left or right for left, right in zip(date_flags, time_flags)):
        return "datetime" if any(time_flags) else "date"
    if all(len(_token(value)) <= 255 for value in filled):
        return "string"
    return "text"


def _looks_int(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    text = _token(value)
    if text.startswith("-"):
        text = text[1:]
    return text.isdigit()


def _looks_number(value) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, (int, float)):
        return True
    try:
        float(_token(value))
        return True
    except ValueError:
        return False


def _looks_date(value) -> bool:
    if isinstance(value, datetime):
        return False
    if isinstance(value, date):
        return True
    text = _token(value)
    if len(text) != 10:
        return False
    try:
        date.fromisoformat(text)
        return True
    except ValueError:
        return False


def _looks_datetime(value) -> bool:
    if isinstance(value, datetime):
        return True
    text = _token(value)
    if len(text) < 16:
        return False
    try:
        datetime.fromisoformat(text.replace(" ", "T"))
        return True
    except ValueError:
        return False


def _has_import_values(rows: list[dict], names: set[str]) -> bool:
    """这些列里有没有真正要写入的值。"""

    for raw in rows:
        picked = {key: raw.get(key) for key in names if key in raw}
        if any(_filled(value) for value in picked.values()):
            return True
    return False


def create_sheet_from_file(engine, title: str, filename: str, data: bytes) -> tuple[str, int]:
    """按上传文件新建自己的表，并导入里面的行。中途失败就不留下这张表。"""

    headers, rows = read_new_sheet_file(filename, data)
    specs = []
    seen: set[str] = set()
    for header in headers:
        column = str(header).strip()
        if not column or column.lower() in {"id", "embedding"} or column in seen:
            continue
        seen.add(column)
        specs.append({"name": column, "type": _guess_kind([row.get(column) for row in rows])})
    if not specs:
        raise ValueError("文件里没有可用的列。Excel 或 CSV 的第一行要是列名。")
    sheet = create_user_sheet(engine, title, specs)
    names = {item["name"] for item in specs}
    if not _has_import_values(rows, names):
        return sheet, 0
    table = load_table(engine, sheet)
    if table is None:
        drop_user_sheet(engine, sheet)
        raise ValueError("表已建好，但没有读出来")
    db = Session(engine)
    try:
        count = import_rows(db, table, rows)
    except Exception:
        db.close()
        drop_user_sheet(engine, sheet)
        raise
    db.close()
    return sheet, count
