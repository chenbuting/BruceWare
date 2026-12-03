"""扫数据库里的表，做通用增删改查。只动记录，不动磁盘文件。"""

# 表名必须能当标识符，避免拼进 SQL

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from sqlalchemy import Boolean, Column, MetaData, String, Table, func, inspect, or_, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session
from sqlalchemy.sql.sqltypes import Date, DateTime, Float, Integer, Numeric, Text

# 向量和文件路径只展示，不让改
_READONLY_NAMES = {
    "id",
    "embedding",
    "vector_stamp",
    "embedding_profile",
    "profile",
    "rel_path",
    "files_ref",
    "source_name",
}

# 系统表不列出
_SKIP_TABLES = {"sqlite_sequence", "alembic_version"}
# FTS5 虚拟表和它的影子表不在数据页露出，避免误改。
_SKIP_PREFIXES = ("kb_docs_fts",)

# 这三张表带着原件，或跟着资料走。数据页只让看和改字。
# 在这里新增或删除，会留下没有文件的行，或让切片、图和资料对不上。
_ROW_LOCKS = {
    "kb_documents": "资料请到知识库里删除。那里会一起清掉原件、切片和抽出的图。",
    "kb_chunks": "切片不要在这里增删。请到知识库里处理整份资料。",
    "kb_assets": "抽出的图不要在这里增删。请到知识库里处理整份资料。",
    "kb_mind_nodes": "图谱不要在这里增删。请到知识库的深度目录里整理。",
    "kb_mind_edges": "图谱不要在这里增删。请到知识库的深度目录里整理。",
    "kb_mind_evidence": "图谱不要在这里增删。请到知识库的深度目录里整理。",
    "kb_mind_media": "音视频转写不要在这里增删。请到知识库的深度目录里整理。",
}


def row_lock_message(table_name: str) -> str:
    """数据页禁止新增和删除时，返回给用户看的原因。空字符串表示允许。"""

    return _ROW_LOCKS.get(table_name, "")


# 用户在数据页自己建的表，都用这个前缀，避免删到知识库等原有表。
SHEET_PREFIX = "sheet_"
# 新建列时用的类型。键是接口里的名字，值是写进数据库的类型。
_SHEET_TYPES = {
    "text": "TEXT",
    "string": "VARCHAR(255)",
    "integer": "INTEGER",
    "number": "REAL",
    "date": "DATE",
    "datetime": "DATETIME",
    "boolean": "BOOLEAN",
}
_SHEET_TYPE_HINT = "TEXT、VARCHAR、INTEGER、REAL、DATE、DATETIME、BOOLEAN"


def is_user_sheet(table_name: str) -> bool:
    """是不是数据页里自己新建的表。"""

    return table_name.startswith(SHEET_PREFIX) and _safe_name(table_name)


def import_block_message(table_name: str) -> str:
    """系统模块的表只能导出。自己新建的表才可以导入。"""

    if is_user_sheet(table_name):
        return ""
    return "这是系统模块的表，只能导出，不能导入。以免把原来的数据结构改乱。"


def sheet_table_name(title: str) -> str:
    """把用户起的名字收成表名。已带前缀的不再加第二次。"""

    text_name = (title or "").strip()
    if not text_name:
        raise ValueError("请填写表格名称")
    physical = text_name if text_name.startswith(SHEET_PREFIX) else f"{SHEET_PREFIX}{text_name}"
    if not _safe_name(physical) or len(physical) > 48:
        raise ValueError("表格名称只能用文字、数字和下划线，不能有空格，也不能太长")
    return physical


def _column_name(name: str) -> str:
    """列名按表格原文来，可以是中文、空格和括号。编号 id 留给数据库自己用。"""

    text_name = (name or "").strip()
    if not text_name or text_name.lower() == "id" or len(text_name) > 40:
        raise ValueError(f"列名不合适：{name or '空'}。不要用编号，也不要太长")
    if any(ord(char) < 32 or char in "\"'`;\\" for char in text_name):
        raise ValueError(f"列名不合适：{name}。不要带引号或分号")
    return text_name


def _quote(engine: Engine, name: str) -> str:
    return engine.dialect.identifier_preparer.quote(name)


def refresh_tables(engine: Engine) -> None:
    """建表或加列后清掉结构缓存，避免页面还看到旧表。"""

    inspect(engine).clear_cache()


def create_user_sheet(engine: Engine, title: str, columns: list[dict]) -> str:
    """按用户起的名字和列，建一张自己的表。编号由数据库自动加。"""

    physical = sheet_table_name(title)
    refresh_tables(engine)
    if physical in inspect(engine).get_table_names():
        raise ValueError("已经有同名的表")
    specs: list[tuple[str, str]] = []
    seen: set[str] = set()
    for item in columns or []:
        col_name = _column_name(str(item.get("name") or ""))
        kind = str(item.get("type") or "text")
        if kind not in _SHEET_TYPES:
            raise ValueError(f"列类型请用 {_SHEET_TYPE_HINT}")
        if col_name in seen:
            raise ValueError(f"列名重复：{col_name}")
        seen.add(col_name)
        specs.append((col_name, kind))
    if not specs:
        raise ValueError("至少加一列")
    if len(specs) > 30:
        raise ValueError("一次最多 30 列")
    type_of = {
        "text": Text(),
        "string": String(255),
        "integer": Integer(),
        "number": Float(),
        "date": Date(),
        "datetime": DateTime(),
        "boolean": Boolean(),
    }
    table = Table(
        physical,
        MetaData(),
        Column("id", Integer, primary_key=True, autoincrement=True),
        *[Column(col_name, type_of[kind], nullable=True) for col_name, kind in specs],
    )
    table.create(bind=engine)
    refresh_tables(engine)
    return physical


def add_sheet_column(engine: Engine, table_name: str, column_name: str, kind: str) -> None:
    """给自己的表再加一列。原有的行这一列先是空的。"""

    if not is_user_sheet(table_name):
        raise ValueError("只能给自己新建的表加列")
    if load_table(engine, table_name) is None:
        raise ValueError("没有这张表")
    col_name = _column_name(column_name)
    table = load_table(engine, table_name)
    if table is not None and col_name in {col.name for col in table.columns}:
        raise ValueError("已经有这一列")
    sql_type = _SHEET_TYPES.get(kind or "text")
    if not sql_type:
        raise ValueError(f"列类型请用 {_SHEET_TYPE_HINT}")
    stmt = f"ALTER TABLE {_quote(engine, table_name)} ADD COLUMN {_quote(engine, col_name)} {sql_type}"
    with engine.begin() as conn:
        conn.execute(text(stmt))
    refresh_tables(engine)


def drop_user_sheet(engine: Engine, table_name: str) -> None:
    """删掉自己新建的整张表。知识库等原有表不能从这里删。"""

    if not is_user_sheet(table_name):
        raise ValueError("只能删除自己新建的表")
    table = load_table(engine, table_name)
    if table is None:
        raise ValueError("没有这张表")
    table.drop(bind=engine)
    refresh_tables(engine)


_TABLE_LABELS = {
    "portal_links": "网站入口",
    "resume_docs": "简历",
    "resume_interviews": "模拟面试",
    "resume_interview_messages": "面试对话",
    "wardrobe_items": "衣服",
    "wardrobe_looks": "搭配",
    "wardrobe_styles": "风格",
    "kb_libraries": "知识库",
    "kb_folders": "文件夹",
    "kb_documents": "资料",
    "kb_chunks": "切片",
    "kb_assets": "抽出的图",
    "kb_sessions": "对话",
    "kb_session_turns": "问答",
    "kb_mind_nodes": "图谱节点",
    "kb_mind_edges": "图谱关系",
    "kb_mind_evidence": "图谱原句",
    "kb_mind_media": "音视频转写",
    "drive_orders": "订单",
    "drive_products": "货品",
}


def _safe_name(name: str) -> bool:
    return bool(name) and name.isidentifier() and not name.startswith("_")


def list_table_names(engine: Engine) -> list[str]:
    """当前库里能管的表名。"""

    names = []
    for name in inspect(engine).get_table_names():
        if name in _SKIP_TABLES or name.startswith(_SKIP_PREFIXES) or not _safe_name(name):
            continue
        names.append(name)
    return names


def load_table(engine: Engine, name: str) -> Table | None:
    """按表名反射。名字不合法或没有这张表则空。"""

    if not _safe_name(name) or name in _SKIP_TABLES or name.startswith(_SKIP_PREFIXES):
        return None
    if name not in inspect(engine).get_table_names():
        return None
    return Table(name, MetaData(), autoload_with=engine)


def column_readonly(name: str) -> bool:
    return name.lower() in _READONLY_NAMES


def _type_name(col) -> str:
    raw = type(col.type).__name__.lower()
    if "int" in raw:
        return "integer"
    if "date" in raw:
        return "datetime"
    if "num" in raw or "float" in raw or "real" in raw:
        return "number"
    return "text"


def describe_table(table: Table) -> dict:
    """一张表的列说明，给前端画表单。"""

    pk = {col.name for col in table.primary_key.columns}
    columns = []
    for col in table.columns:
        columns.append(
            {
                "name": col.name,
                "type": _type_name(col),
                "sql_type": str(col.type),
                "readonly": column_readonly(col.name) or col.name in pk,
                "primary": col.name in pk,
                "nullable": bool(col.nullable),
            }
        )
    return {
        "name": table.name,
        "label": table.name[len(SHEET_PREFIX) :] if is_user_sheet(table.name) else _TABLE_LABELS.get(table.name, table.name),
        "columns": columns,
        "row_lock": row_lock_message(table.name),
    }


def _cell(value: Any, *, preview: bool) -> Any:
    if value is None:
        return None
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, bytes):
        text = value.decode("utf-8", errors="replace")
    else:
        text = value
    if preview and isinstance(text, str) and len(text) > 80:
        return text[:80] + "…"
    if isinstance(text, (str, int, float, bool)):
        return text
    return str(text)


def row_dict(table: Table, row, *, preview: bool) -> dict:
    data = {}
    mapping = row._mapping if hasattr(row, "_mapping") else row
    for col in table.columns:
        data[col.name] = _cell(mapping[col.name], preview=preview)
    return data


def primary_column(table: Table):
    cols = list(table.primary_key.columns)
    return cols[0] if cols else None


def coerce_pk(table: Table, raw: str):
    col = primary_column(table)
    if col is None:
        return raw
    if isinstance(col.type, Integer):
        return int(raw)
    return raw


def coerce_value(col, value: Any):
    """把前端送来的值收成列能存的类型。空串在可空列上当空。"""

    if value is None:
        return None
    if isinstance(value, str) and value.strip() == "":
        if isinstance(col.type, (DateTime, Date)):
            return None
        return None if col.nullable else ""
    if isinstance(col.type, Boolean):
        flag = str(value).strip().lower()
        if flag in {"1", "true", "yes", "是"}:
            return True
        if flag in {"0", "false", "no", "否"}:
            return False
        raise ValueError("是否列请填 1、0、是或否")
    if isinstance(col.type, Integer):
        return int(value)
    if isinstance(col.type, (Numeric, Float)):
        return float(value)
    if isinstance(col.type, DateTime):
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text)
    if isinstance(col.type, Date):
        return date.fromisoformat(str(value).strip()[:10])
    return value


def writable_values(table: Table, values: dict, *, creating: bool) -> dict:
    """去掉只读列。新增时编号也去掉，让数据库自己加。"""

    cleaned = {}
    pk = {col.name for col in table.primary_key.columns}
    for col in table.columns:
        if col.name not in values:
            continue
        if column_readonly(col.name) or (creating and col.name in pk):
            continue
        cleaned[col.name] = coerce_value(col, values[col.name])
    if creating:
        for col in table.columns:
            if col.name in pk or column_readonly(col.name):
                continue
            if cleaned.get(col.name) is not None:
                continue
            time_col = col.name in {"created_at", "updated_at"} or isinstance(col.type, DateTime)
            if time_col and not col.nullable:
                cleaned[col.name] = datetime.utcnow()
    return cleaned


def search_filter(table: Table, q: str):
    """在文本列里模糊找。"""

    text = (q or "").strip()
    if not text:
        return None
    needle = f"%{text}%"
    parts = []
    for col in table.columns:
        if _type_name(col) != "text":
            continue
        parts.append(col.ilike(needle) if hasattr(col, "ilike") else col.like(needle))
    if not parts:
        return None
    return or_(*parts)


def fetch_rows(db: Session, table: Table, *, page: int, page_size: int, q: str) -> tuple[list, int]:
    """分页列出，按主键倒序。"""

    pk = primary_column(table)
    cond = search_filter(table, q)
    count_stmt = select(func.count()).select_from(table)
    stmt = select(table)
    if cond is not None:
        count_stmt = count_stmt.where(cond)
        stmt = stmt.where(cond)
    total = int(db.execute(count_stmt).scalar() or 0)
    if pk is not None:
        stmt = stmt.order_by(pk.desc())
    page = max(1, page)
    page_size = min(100, max(1, page_size))
    stmt = stmt.offset((page - 1) * page_size).limit(page_size)
    rows = db.execute(stmt).all()
    return rows, total


def get_row(db: Session, table: Table, pk_value):
    pk = primary_column(table)
    if pk is None:
        return None
    return db.execute(select(table).where(pk == pk_value)).first()
