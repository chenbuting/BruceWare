"""数据模块接口：列出表，对行做增删改查。"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, insert, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.response import fail, ok
from app.data.io import create_sheet_from_file, export_sql, export_xlsx, import_rows, read_table_file
from app.data.tables import (
    add_sheet_column,
    coerce_pk,
    create_user_sheet,
    describe_table,
    drop_user_sheet,
    fetch_rows,
    get_row,
    list_table_names,
    load_table,
    primary_column,
    row_dict,
    row_lock_message,
    writable_values,
)
from app.db.session import get_db, get_engine

router = APIRouter()


class RowIn(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)


class SheetColumnIn(BaseModel):
    name: str = ""
    type: str = "text"


class SheetIn(BaseModel):
    title: str = ""
    columns: list[SheetColumnIn] = Field(default_factory=list)


def _table_or_fail(name: str):
    table = load_table(get_engine(), name)
    if table is None:
        return None, fail("没有这张表", 404)
    return table, None


def _row_lock_or_none(table):
    """知识库资料、切片、图不允许在数据页新增或删除。"""

    message = row_lock_message(table.name)
    if message:
        return fail(message)
    return None


@router.get("/data/tables")
def list_tables():
    """扫当前库里的表和列。"""

    engine = get_engine()
    items = []
    for name in list_table_names(engine):
        table = load_table(engine, name)
        if table is None:
            continue
        items.append(describe_table(table))
    return ok({"items": items})


@router.get("/data/tables/{table_name}/rows")
def list_rows(table_name: str, page: int = 1, page_size: int = 30, q: str = "", db: Session = Depends(get_db)):
    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    rows, total = fetch_rows(db, table, page=page, page_size=page_size, q=q)
    return ok(
        {
            "items": [row_dict(table, row, preview=True) for row in rows],
            "total": total,
            "page": max(1, page),
            "page_size": min(100, max(1, page_size)),
        }
    )


@router.get("/data/tables/{table_name}/rows/{row_id}")
def read_row(table_name: str, row_id: str, db: Session = Depends(get_db)):
    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    try:
        pk_value = coerce_pk(table, row_id)
    except ValueError:
        return fail("编号不对")
    row = get_row(db, table, pk_value)
    if row is None:
        return fail("这条记录不存在", 404)
    return ok(row_dict(table, row, preview=False))


@router.post("/data/tables/{table_name}/rows")
def create_row(table_name: str, body: RowIn, db: Session = Depends(get_db)):
    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    locked = _row_lock_or_none(table)
    if locked is not None:
        return locked
    try:
        values = writable_values(table, body.values, creating=True)
        result = db.execute(insert(table).values(**values))
        db.commit()
    except (TypeError, ValueError):
        return fail("有字段格式不对")
    except IntegrityError:
        db.rollback()
        return fail("缺了必填项，或和其他记录冲突")
    pk = primary_column(table)
    new_id = result.inserted_primary_key[0] if result.inserted_primary_key else None
    if pk is None or new_id is None:
        return ok(values)
    row = get_row(db, table, new_id)
    return ok(row_dict(table, row, preview=False) if row else values)


@router.put("/data/tables/{table_name}/rows/{row_id}")
def update_row(table_name: str, row_id: str, body: RowIn, db: Session = Depends(get_db)):
    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    pk = primary_column(table)
    if pk is None:
        return fail("这张表没有主键，不能改")
    try:
        pk_value = coerce_pk(table, row_id)
        values = writable_values(table, body.values, creating=False)
    except (TypeError, ValueError):
        return fail("有字段格式不对")
    row = get_row(db, table, pk_value)
    if row is None:
        return fail("这条记录不存在", 404)
    if values:
        try:
            db.execute(update(table).where(pk == pk_value).values(**values))
            db.commit()
        except IntegrityError:
            db.rollback()
            return fail("缺了必填项，或和其他记录冲突")
    fresh = get_row(db, table, pk_value)
    return ok(row_dict(table, fresh, preview=False) if fresh else values)


@router.delete("/data/tables/{table_name}/rows/{row_id}")
def delete_row(table_name: str, row_id: str, db: Session = Depends(get_db)):
    """只删表里的行，不删磁盘文件。"""

    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    locked = _row_lock_or_none(table)
    if locked is not None:
        return locked
    pk = primary_column(table)
    if pk is None:
        return fail("这张表没有主键，不能删")
    try:
        pk_value = coerce_pk(table, row_id)
    except ValueError:
        return fail("编号不对")
    row = get_row(db, table, pk_value)
    if row is None:
        return fail("这条记录不存在", 404)
    db.execute(delete(table).where(pk == pk_value))
    db.commit()
    return ok(True)


@router.get("/data/tables/{table_name}/export")
def export_table(table_name: str, format: str = Query("xlsx"), db: Session = Depends(get_db)):
    """把当前表下载成 Excel，或下载成 INSERT 语句。"""

    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    kind = (format or "xlsx").lower()
    if kind == "sql":
        data = export_sql(db, table)
        filename = quote(f"{table_name}.sql")
        media_type = "application/sql; charset=utf-8"
    elif kind == "xlsx":
        data = export_xlsx(db, table)
        filename = quote(f"{table_name}.xlsx")
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    else:
        return fail("只能导出 Excel 或 SQL")
    return Response(
        content=data,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )


@router.post("/data/tables/{table_name}/import")
async def import_table(table_name: str, file: UploadFile = File(...), db: Session = Depends(get_db)):
    """把 Excel、CSV 或 INSERT 语句追加进当前表。"""

    table, err = _table_or_fail(table_name)
    if err is not None:
        return err
    raw = await file.read()
    if len(raw) > 8 * 1024 * 1024:
        return fail("文件太大，请不要超过 8MB")
    try:
        rows = read_table_file(file.filename or "", raw, table.name)
        count = import_rows(db, table, rows)
    except ValueError as exc:
        return fail(str(exc))
    return ok({"inserted": count})


@router.post("/data/sheets/import")
async def create_sheet_by_file(title: str = Form(""), file: UploadFile = File(...)):
    """用 Excel、CSV 或 SQL 新建自己的表，并导入里面的行。"""

    raw = await file.read()
    if len(raw) > 8 * 1024 * 1024:
        return fail("文件太大，请不要超过 8MB")
    try:
        name, count = create_sheet_from_file(get_engine(), title, file.filename or "", raw)
    except ValueError as exc:
        return fail(str(exc))
    table = load_table(get_engine(), name)
    if table is None:
        return fail("表已建好，但没有读出来")
    data = describe_table(table)
    data["inserted"] = count
    return ok(data)


@router.post("/data/sheets")
def create_sheet(body: SheetIn):
    """按名称和列新建一张自己的表。"""

    try:
        name = create_user_sheet(get_engine(), body.title, [item.model_dump() for item in body.columns])
    except ValueError as exc:
        return fail(str(exc))
    table = load_table(get_engine(), name)
    if table is None:
        return fail("表已建好，但没有读出来")
    return ok(describe_table(table))


@router.post("/data/sheets/{table_name}/columns")
def create_sheet_column(table_name: str, body: SheetColumnIn):
    """给自己的表再加一列。"""

    try:
        add_sheet_column(get_engine(), table_name, body.name, body.type)
    except ValueError as exc:
        return fail(str(exc))
    table = load_table(get_engine(), table_name)
    if table is None:
        return fail("没有这张表", 404)
    return ok(describe_table(table))


@router.delete("/data/sheets/{table_name}")
def delete_sheet(table_name: str):
    """删除自己新建的整张表。"""

    try:
        drop_user_sheet(get_engine(), table_name)
    except ValueError as exc:
        return fail(str(exc))
    return ok(True)
