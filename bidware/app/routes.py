"""BidWare 自己的接口。页面和工作台都走这里。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, File, UploadFile
from fastapi.responses import JSONResponse

from app.catalog import bidder_fields, flow_steps, mode_by_id, modes, parse_items, public_item, writing_options
from app.config import app_config, model_public, phrase, public_base, save_model_settings
from app.extract import ExtractError, allowed_suffixes, extract_text
from app.jobs import start_parse
from app.llm import complete
from app import store

router = APIRouter()


def ok(data: Any = None) -> dict:
    return {"ok": True, "data": data, "message": ""}


def fail(message: str, status_code: int = 400) -> JSONResponse:
    return JSONResponse(status_code=status_code, content={"ok": False, "data": None, "message": message})


@router.get("/meta")
def meta():
    """页面要的写法、解析项、字段和上传限制。"""

    cfg = app_config()
    return ok(
        {
            "name": "BidWare",
            "modes": modes(),
            "items": [public_item(item) for item in parse_items()],
            "bidder_fields": bidder_fields(),
            "steps": flow_steps(),
            "writing": writing_options(),
            "suffixes": allowed_suffixes(),
            "section_item": cfg.get("section_item") or "",
            "section_field": cfg.get("section_field") or "",
            "max_upload_mb": cfg.get("max_upload_mb") or 0,
        }
    )


@router.get("/settings/model")
def get_model():
    return ok(model_public())


@router.post("/settings/model")
def put_model(body: dict[str, Any]):
    try:
        return ok(save_model_settings(body))
    except ValueError as exc:
        return fail(str(exc))


@router.post("/settings/model/test")
def test_model():
    """发一句很短的话，用来确认模型配置能通。"""

    try:
        reply = complete("只回复 OK")
    except ValueError as exc:
        return fail(str(exc))
    return ok({"reply": reply[:200]})


@router.get("/bidder")
def get_bidder():
    return ok({"fields": bidder_fields(), "values": store.load_bidder()})


@router.put("/bidder")
def put_bidder(body: dict[str, Any]):
    return ok({"fields": bidder_fields(), "values": store.save_bidder(body)})


@router.get("/projects")
def get_projects():
    return ok({"items": store.list_projects()})


@router.post("/projects")
def post_project(body: dict[str, Any]):
    try:
        data = store.create_project(str(body.get("name") or ""), str(body.get("mode") or ""))
    except ValueError as exc:
        return fail(str(exc))
    return ok(store.public_project(data))


@router.get("/projects/{project_id}")
def get_one(project_id: str):
    try:
        data = store.get_project(project_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    return ok({"project": store.public_project(data), "results": store.list_results(project_id)})


@router.put("/projects/{project_id}")
def put_project(project_id: str, body: dict[str, Any]):
    try:
        data = store.update_project(project_id, body)
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))
    return ok(store.public_project(data))


@router.delete("/projects/{project_id}")
def remove_project(project_id: str):
    try:
        store.delete_project(project_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    return ok(True)


@router.post("/projects/{project_id}/files")
async def post_file(project_id: str, file: UploadFile = File(...)):
    name = (file.filename or "").strip()
    suffix = ""
    if "." in name:
        suffix = "." + name.rsplit(".", 1)[-1].lower()
    if suffix not in allowed_suffixes():
        return fail("只能上传：" + "、".join(allowed_suffixes()))
    raw = await file.read()
    limit = store.upload_limit_bytes()
    if limit and len(raw) > limit:
        return fail(f"文件超过 {app_config().get('max_upload_mb')} MB")
    try:
        store.get_project(project_id)
        text = extract_text(name, raw)
    except KeyError as exc:
        return fail(str(exc), 404)
    except ExtractError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(str(exc) or phrase("no_text"))
    record = store.add_file(project_id, name, raw, text)
    return ok(record)


@router.get("/projects/{project_id}/files/{file_id}/text")
def file_text(project_id: str, file_id: str):
    try:
        return ok(store.read_file_text(project_id, file_id))
    except KeyError as exc:
        return fail(str(exc), 404)


@router.delete("/projects/{project_id}/files/{file_id}")
def remove_file(project_id: str, file_id: str):
    try:
        store.delete_file(project_id, file_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    return ok(True)


@router.post("/projects/{project_id}/parse")
def post_parse(project_id: str):
    """按这种写法的配置开始解析，页面不需要再勾选。"""

    try:
        project = store.get_project(project_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    mode = mode_by_id(str(project.get("mode") or ""))
    item_ids: list[str] = []
    if mode:
        for item_id in list(mode["items"]) + list(mode["optional"]):
            if item_id not in item_ids:
                item_ids.append(item_id)
    try:
        return ok(start_parse(project_id, item_ids))
    except ValueError as exc:
        return fail(str(exc))


@router.get("/health-info")
def health_info():
    """给页面底部看的地址，方便核对没有写死端口。"""

    return ok({"url": public_base()})
