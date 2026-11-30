"""问数接口。只列出自己新建的表，也只查询这些表。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.ask.query import answer_question, answer_with_sql, plan_sql
from app.core.response import fail, ok
from app.data.tables import describe_table, is_user_sheet, list_table_names, load_table
from app.db.session import get_engine

router = APIRouter()


class AskIn(BaseModel):
    table: str = ""
    question: str = ""


class AskRunIn(BaseModel):
    question: str = ""
    sql: str = ""


def _tables_for(table_name: str):
    """不指定表时，拿出全部自己的表。指定了就只拿那一张。"""

    engine = get_engine()
    tables = []
    if (table_name or "").strip():
        if not is_user_sheet(table_name):
            return engine, None, fail("只能问你自己新建的表")
        table = load_table(engine, table_name)
        if table is None:
            return engine, None, fail("没有这张表", 404)
        tables.append(table)
    else:
        for name in list_table_names(engine):
            if not is_user_sheet(name):
                continue
            table = load_table(engine, name)
            if table is not None:
                tables.append(table)
        if not tables:
            return engine, None, fail("还没有自己的表。请先到数据页新建。")
    return engine, tables, None


def _question_or_fail(question: str):
    text = (question or "").strip()
    if not text:
        return "", fail("请先写一个问题")
    if len(text) > 500:
        return "", fail("问题太长了，请缩短到 500 字以内")
    return text, None


@router.post("/ask/sql")
def ask_sql(body: AskIn):
    """先把问题写成 SQL，页面可以马上显示，然后再执行。"""

    question, err = _question_or_fail(body.question)
    if err is not None:
        return err
    engine, tables, err = _tables_for(body.table)
    if err is not None:
        return err
    try:
        sql = plan_sql(engine, tables, question)
    except ValueError as exc:
        return fail(str(exc))
    return ok({"sql": sql})


@router.post("/ask/run")
def ask_run(body: AskRunIn):
    """执行刚才写出的 SQL。会再检查一遍，只查自己的表。"""

    question, err = _question_or_fail(body.question)
    if err is not None:
        return err
    sql = (body.sql or "").strip()
    if not sql:
        return fail("还没有查询语句")
    engine, tables, err = _tables_for("")
    if err is not None:
        return err
    try:
        result = answer_with_sql(engine, tables, question, sql)
    except ValueError as exc:
        return fail(str(exc))
    return ok(result)


@router.get("/ask/sheets")
def list_sheets():
    """只返回数据页里自己新建的表。系统模块的表不在这里问。"""

    engine = get_engine()
    items = []
    for name in list_table_names(engine):
        if not is_user_sheet(name):
            continue
        table = load_table(engine, name)
        if table is None:
            continue
        info = describe_table(table)
        items.append({"name": info["name"], "label": info["label"], "columns": info["columns"]})
    return ok({"items": items})


@router.post("/ask/query")
def ask_query(body: AskIn):
    """用一句话查自己新建的表。不指定表时，这些表一起查。"""

    question, err = _question_or_fail(body.question)
    if err is not None:
        return err
    engine, tables, err = _tables_for(body.table)
    if err is not None:
        return err
    try:
        result = answer_question(engine, tables, question)
    except ValueError as exc:
        return fail(str(exc))
    return ok(result)
