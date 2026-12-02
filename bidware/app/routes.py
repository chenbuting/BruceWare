"""BidWare 自己的接口。页面和工作台都走这里。"""

from __future__ import annotations

from typing import Any

from urllib.parse import quote

from fastapi import APIRouter, Body, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response

from app.catalog import bidder_fields, content_modes, flow_steps, mode_by_id, modes, outline_attrs, parse_items, public_item, writing_options
from app.compose import export_docx, pause_draft, rewrite_draft, save_facts, save_outline, start_draft, start_facts, start_outline
from app.config import app_config, image_public, model_public, phrase, public_base, save_image_settings, save_model_settings
from app.figure import public_options as figure_options
from app.library import add_document, create_folder, delete_document, delete_folder, public_library as document_library, public_text, search as search_library
from app.templates import copy_template, delete_template, public_templates, save_template
from app.duplicate import add_file as add_duplicate_file
from app.duplicate import export_csv, public_check, remove_file as remove_duplicate_file, start_check
from app.credential import add_image, delete_image, delete_record, image_file, public_library, save_record, save_values, save_watermark
from app.extract import ExtractError, allowed_suffixes, extract_text
from app.reject import add_file as add_reject_file
from app.reject import delete_finding, export_csv as export_reject_csv, public_check as public_reject
from app.reject import remove_file as remove_reject_file, save_checks, save_items, set_step, start_extract, start_run
from app.jobs import selected_parse_ids, start_parse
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
            "figure": figure_options(),
            "templates": public_templates(),
            "outline_attrs": outline_attrs(),
            "content_modes": [
                {"id": item["id"], "label": item["label"]} for item in content_modes()
            ],
            "suffixes": allowed_suffixes(),
            "section_item": cfg.get("section_item") or "",
            "section_field": cfg.get("section_field") or "",
            "max_upload_mb": cfg.get("max_upload_mb") or 0,
            "phrases": {
                "parse_retry": phrase("parse_retry"),
                "parse_retry_started": phrase("parse_retry_started"),
            },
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


@router.get("/settings/image")
def get_image():
    return ok(image_public())


@router.post("/settings/image")
def put_image(body: dict[str, Any]):
    try:
        return ok(save_image_settings(body))
    except ValueError as exc:
        return fail(str(exc))


@router.post("/settings/image/test")
def test_image():
    """真正请求一次生图，用来确认生图配置能通。"""

    from app.figure import fetch_image

    try:
        fetch_image("一个浅灰色方块，白色背景")
    except ValueError as exc:
        return fail(str(exc))
    return ok({"ok": True})


@router.get("/library")
def get_library():
    """文档知识库的文件夹和文档列表。"""

    return ok(document_library())


@router.post("/library/folders")
def post_folder(body: dict[str, Any]):
    try:
        return ok(create_folder(str(body.get("name") or "")))
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/library/folders/{folder_id}")
def remove_folder(folder_id: str):
    try:
        return ok(delete_folder(folder_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.post("/library/docs")
async def post_library_doc(folder_id: str = Form(""), file: UploadFile = File(...)):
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
        return ok(add_document(folder_id, name, raw))
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/library/docs/{doc_id}")
def remove_library_doc(doc_id: str):
    try:
        return ok(delete_document(doc_id))
    except KeyError as exc:
        return fail(str(exc), 404)


@router.get("/library/docs/{doc_id}")
def library_doc(doc_id: str):
    try:
        return ok(public_text(doc_id))
    except KeyError as exc:
        return fail(str(exc), 404)


@router.get("/library/search")
def library_search(q: str = ""):
    return ok(search_library(q))


@router.get("/templates")
def get_templates():
    return ok(public_templates())


@router.post("/templates/copy")
def post_template_copy(body: dict[str, Any]):
    try:
        return ok(copy_template(str(body.get("id") or ""), str(body.get("label") or "")))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.put("/templates/{template_id}")
def put_template(template_id: str, body: dict[str, Any]):
    try:
        return ok(save_template(template_id, body))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/templates/{template_id}")
def remove_template(template_id: str):
    try:
        return ok(delete_template(template_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.get("/bidder")
def get_bidder():
    return ok({"fields": bidder_fields(), "values": store.load_bidder()})


@router.put("/bidder")
def put_bidder(body: dict[str, Any]):
    return ok({"fields": bidder_fields(), "values": store.save_bidder(body)})


@router.get("/credential")
def get_credential():
    """资信库全部分类、单值字段和记录。"""

    return ok(public_library())


@router.put("/credential/sections/{section_id}")
def put_credential_values(section_id: str, body: dict[str, Any]):
    try:
        return ok(save_values(section_id, body))
    except ValueError as exc:
        return fail(str(exc))


@router.put("/credential/watermark")
def put_watermark(body: dict[str, Any]):
    try:
        return ok(save_watermark(body))
    except ValueError as exc:
        return fail(str(exc))


@router.post("/credential/{section_id}/records")
def post_record(section_id: str, body: dict[str, Any]):
    try:
        return ok(save_record(section_id, "", body))
    except ValueError as exc:
        return fail(str(exc))


@router.put("/credential/{section_id}/records/{record_id}")
def put_record(section_id: str, record_id: str, body: dict[str, Any]):
    try:
        return ok(save_record(section_id, record_id, body))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/credential/{section_id}/records/{record_id}")
def remove_record(section_id: str, record_id: str):
    try:
        return ok(delete_record(section_id, record_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.post("/credential/{section_id}/records/{record_id}/images")
async def post_record_image(section_id: str, record_id: str, file: UploadFile = File(...)):
    name = (file.filename or "").strip()
    raw = await file.read()
    limit = store.upload_limit_bytes()
    if limit and len(raw) > limit:
        return fail(f"文件超过 {app_config().get('max_upload_mb')} MB")
    try:
        return ok(add_image(section_id, record_id, name, raw))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/credential/images/{image_id}")
def remove_image(image_id: str):
    try:
        return ok(delete_image(image_id))
    except KeyError as exc:
        return fail(str(exc), 404)


@router.get("/credential/images/{image_id}")
def get_image(image_id: str):
    try:
        path = image_file(image_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    return FileResponse(path)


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
    return ok(
        {
            "project": store.public_project(data),
            "results": store.list_results(project_id),
            "outline": store.load_outline(project_id),
            "facts": store.load_facts(project_id),
            "drafts": store.list_drafts(project_id),
        }
    )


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


@router.post("/projects/{project_id}/source")
async def post_source(project_id: str, file: UploadFile = File(...)):
    """上传旧方案。不改已经生成的目录和正文。"""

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
        return ok(store.add_source(project_id, name, raw, text))
    except KeyError as exc:
        return fail(str(exc), 404)
    except (ExtractError, ValueError) as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(str(exc) or phrase("no_text"))


@router.delete("/projects/{project_id}/source")
def delete_source(project_id: str):
    try:
        return ok(store.remove_source(project_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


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
def post_parse(project_id: str, body: dict[str, Any] | None = Body(default=None)):
    """按这种写法的配置开始解析。body.item_ids 有值时只重跑这几项。"""

    try:
        project = store.get_project(project_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    mode = mode_by_id(str(project.get("mode") or ""))
    item_ids: list[str] = []
    if mode:
        item_ids.extend(list(mode["items"]) + list(mode["optional"]))
    requested = None if body is None or "item_ids" not in body else body.get("item_ids")
    try:
        return ok(start_parse(project_id, selected_parse_ids(item_ids, requested)))
    except ValueError as exc:
        return fail(str(exc))


@router.get("/health-info")
def health_info():
    """给页面底部看的地址，方便核对没有写死端口。"""

    return ok({"url": public_base()})


@router.post("/projects/{project_id}/outline")
def post_outline(project_id: str):
    try:
        return ok(start_outline(project_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.put("/projects/{project_id}/outline")
def put_outline(project_id: str, body: dict[str, Any]):
    try:
        store.get_project(project_id)
        nodes = save_outline(project_id, body.get("nodes"))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))
    return ok(nodes)


@router.post("/projects/{project_id}/facts")
def post_facts(project_id: str):
    try:
        return ok(start_facts(project_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.put("/projects/{project_id}/facts")
def put_facts(project_id: str, body: dict[str, Any]):
    try:
        store.get_project(project_id)
        items = save_facts(project_id, body.get("items"), bool(body.get("clear_drafts")))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))
    return ok(items)


@router.post("/projects/{project_id}/draft")
def post_draft(project_id: str, body: dict[str, Any]):
    try:
        store.get_project(project_id)
        return ok(start_draft(project_id, bool(body.get("replace"))))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.post("/projects/{project_id}/draft/pause")
def post_pause(project_id: str):
    try:
        return ok(pause_draft(project_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.post("/projects/{project_id}/drafts/{node_id}/rewrite")
def post_rewrite(project_id: str, node_id: str, body: dict[str, Any] | None = Body(default=None)):
    """重写一节。body.note 是这一次的修改要求，可以不写。"""

    note = str((body or {}).get("note") or "")
    try:
        store.get_project(project_id)
        return ok(rewrite_draft(project_id, node_id, note))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.get("/projects/{project_id}/export")
def download_export(project_id: str):
    try:
        path = export_docx(project_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))
    return FileResponse(path, filename=path.name)


@router.get("/projects/{project_id}/figures/{node_id}")
def project_figure(project_id: str, node_id: str):
    try:
        store.get_project(project_id)
        path = store.figure_path(project_id, node_id)
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))
    if not path.is_file():
        return fail("没有这张图", 404)
    return FileResponse(path)


@router.get("/duplicate")
def get_duplicate():
    """查重当前这一次的文件和结果。"""

    return ok(public_check())


@router.post("/duplicate/files")
async def post_duplicate_file(role: str = Form(...), file: UploadFile = File(...)):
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
        text = extract_text(name, raw)
        return ok(add_duplicate_file(role, name, raw, text))
    except ExtractError as exc:
        return fail(str(exc))
    except ValueError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(str(exc) or phrase("no_text"))


@router.delete("/duplicate/files/{file_id}")
def delete_duplicate_file(file_id: str):
    try:
        return ok(remove_duplicate_file(file_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.post("/duplicate/run")
def post_duplicate_run():
    try:
        return ok(start_check())
    except ValueError as exc:
        return fail(str(exc))


@router.get("/duplicate/export")
def download_duplicate():
    try:
        file_name, content = export_csv()
    except ValueError as exc:
        return fail(str(exc))
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"},
    )


@router.get("/reject")
def get_reject():
    """废标项检查当前这一次的文件、检查项和结果。"""

    return ok(public_reject())


@router.post("/reject/files")
async def post_reject_file(role: str = Form(...), file: UploadFile = File(...)):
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
        text = extract_text(name, raw)
        return ok(add_reject_file(role, name, raw, text))
    except ExtractError as exc:
        return fail(str(exc))
    except ValueError as exc:
        return fail(str(exc))
    except Exception as exc:
        return fail(str(exc) or phrase("no_text"))


@router.delete("/reject/files/{file_id}")
def delete_reject_file(file_id: str):
    try:
        return ok(remove_reject_file(file_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.put("/reject/step")
def put_reject_step(body: dict[str, Any]):
    try:
        return ok(set_step(str(body.get("step") or "")))
    except ValueError as exc:
        return fail(str(exc))


@router.put("/reject/items")
def put_reject_items(body: dict[str, Any]):
    try:
        return ok(save_items(body.get("items")))
    except ValueError as exc:
        return fail(str(exc))


@router.put("/reject/checks")
def put_reject_checks(body: dict[str, Any]):
    try:
        return ok(save_checks(body.get("checks")))
    except ValueError as exc:
        return fail(str(exc))


@router.post("/reject/extract")
def post_reject_extract():
    try:
        return ok(start_extract())
    except ValueError as exc:
        return fail(str(exc))


@router.post("/reject/run")
def post_reject_run():
    try:
        return ok(start_run())
    except ValueError as exc:
        return fail(str(exc))


@router.delete("/reject/findings/{finding_id}")
def delete_reject_finding(finding_id: str):
    try:
        return ok(delete_finding(finding_id))
    except KeyError as exc:
        return fail(str(exc), 404)
    except ValueError as exc:
        return fail(str(exc))


@router.get("/reject/export")
def download_reject():
    try:
        file_name, content = export_reject_csv()
    except ValueError as exc:
        return fail(str(exc))
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(file_name)}"},
    )
