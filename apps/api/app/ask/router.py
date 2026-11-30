"""问数接口。只列出自己新建的表，也只查询这些表。"""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from app.ask.query import answer_question
from app.core.response import fail, ok
from app.data.tables import describe_table, is_user_sheet, list_table_names, load_table
from app.db.session import get_engine

router = APIRouter()


class AskIn(BaseModel):
    table: str = ""
    question: str = ""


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
    """用一句话查选中的表。查之前会拒绝一切修改语句。"""

    question = (body.question or "").strip()
    if not question:
        return fail("请先写一个问题")
    if len(question) > 500:
        return fail("问题太长了，请缩短到 500 字以内")
    if not is_user_sheet(body.table):
        return fail("只能问你自己新建的表")
    table = load_table(get_engine(), body.table)
    if table is None:
        return fail("没有这张表", 404)
    try:
        result = answer_question(get_engine(), table, question)
    except ValueError as exc:
        return fail(str(exc))
    return ok(result)
