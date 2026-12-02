"""标书项目、投标人资料和解析结果都落在 data 目录。"""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.catalog import bidder_fields, flow_steps, mode_by_id, step_by_id, writing_options
from app.config import app_config, data_path, load_json, save_json


def now_text() -> str:
    return datetime.now(timezone.utc).astimezone().strftime("%Y-%m-%d %H:%M")


def _projects_dir():
    path = data_path("projects_dir")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _project_dir(project_id: str):
    return _projects_dir() / project_id


def _project_file(project_id: str):
    return _project_dir(project_id) / "project.json"


def empty_parse() -> dict[str, Any]:
    return {"status": "idle", "message": "", "current": "", "item_ids": []}


def list_projects() -> list[dict[str, Any]]:
    items = []
    root = _projects_dir()
    if not root.is_dir():
        return items
    for child in root.iterdir():
        if not child.is_dir():
            continue
        data = load_json(child / "project.json")
        if data.get("id"):
            items.append(public_project(data))
    items.sort(key=lambda item: str(item.get("updated_at") or ""), reverse=True)
    return items


def get_project(project_id: str) -> dict[str, Any]:
    data = load_json(_project_file(project_id))
    if not data.get("id"):
        raise KeyError("没有这份标书")
    return data


def public_project(data: dict[str, Any]) -> dict[str, Any]:
    """列表和页面用的项目，不含大段正文。"""

    parse = data.get("parse") if isinstance(data.get("parse"), dict) else empty_parse()
    return {
        "id": data.get("id"),
        "name": data.get("name") or "",
        "mode": data.get("mode") or "",
        "section_name": data.get("section_name") or "",
        "sections": data.get("sections") or [],
        "anonymous": bool(data.get("anonymous")),
        "step": str(data.get("step") or _default_step()),
        "missing_mode": str(data.get("missing_mode") or _default_missing()),
        "word_min": _as_int(data.get("word_min")),
        "word_max": _as_int(data.get("word_max")),
        "section_words": _as_int(data.get("section_words")),
        "word_repair": bool(data.get("word_repair")),
        "settings_locked": _source_locked(str(data.get("id") or ""), data),
        "source_mode": str(data.get("source_mode") or _default_source()),
        "source": _public_source(data.get("source")),
        "source_locked": _source_locked(str(data.get("id") or ""), data),
        "knowledge_ids": [str(item) for item in data.get("knowledge_ids") or []],
        "figure_mode": str(data.get("figure_mode") or _default_figure("mode")),
        "figure_layout": str(data.get("figure_layout") or _default_figure("layout")),
        "figure_ratio": _as_int(data.get("figure_ratio")),
        "template_id": str(data.get("template_id") or _default_template()),
        "created_at": data.get("created_at") or "",
        "updated_at": data.get("updated_at") or "",
        "files": data.get("files") or [],
        "parse": {
            "status": parse.get("status") or "idle",
            "message": parse.get("message") or "",
            "current": parse.get("current") or "",
            "item_ids": parse.get("item_ids") or [],
        },
        "outline_job": _job(data.get("outline_job")),
        "facts_job": _job(data.get("facts_job")),
        "draft_job": _job(data.get("draft_job")),
    }


def save_project(data: dict[str, Any]) -> dict[str, Any]:
    data["updated_at"] = now_text()
    save_json(_project_file(str(data["id"])), data)
    return data


def create_project(name: str, mode_id: str) -> dict[str, Any]:
    title = name.strip()
    if not title:
        raise ValueError("请填写标书名称")
    if mode_by_id(mode_id) is None:
        raise ValueError("请选择写法")
    project_id = uuid.uuid4().hex[:12]
    data = {
        "id": project_id,
        "name": title,
        "mode": mode_id,
        "section_name": "",
        "sections": [],
        "anonymous": False,
        "step": _default_step(),
        "missing_mode": _default_missing(),
        "word_min": 0,
        "word_max": 0,
        "section_words": 0,
        "word_repair": False,
        "source_mode": _default_source(),
        "source": {},
        "knowledge_ids": [],
        "figure_mode": _default_figure("mode"),
        "figure_layout": _default_figure("layout"),
        "figure_ratio": _default_figure("ratio"),
        "template_id": _default_template(),
        "created_at": now_text(),
        "updated_at": now_text(),
        "files": [],
        "parse": empty_parse(),
    }
    _project_dir(project_id).mkdir(parents=True, exist_ok=True)
    save_project(data)
    return data


def update_project(project_id: str, incoming: dict[str, Any]) -> dict[str, Any]:
    data = get_project(project_id)
    _reject_locked_changes(project_id, data, incoming)
    if "name" in incoming:
        title = str(incoming.get("name") or "").strip()
        if not title:
            raise ValueError("请填写标书名称")
        data["name"] = title
    if "mode" in incoming:
        mode_id = str(incoming.get("mode") or "")
        if mode_by_id(mode_id) is None:
            raise ValueError("请选择写法")
        data["mode"] = mode_id
    if "section_name" in incoming:
        data["section_name"] = str(incoming.get("section_name") or "").strip()
    if "anonymous" in incoming:
        data["anonymous"] = bool(incoming.get("anonymous"))
    if "step" in incoming:
        step_id = str(incoming.get("step") or "")
        if step_by_id(step_id) is None:
            raise ValueError("没有这一步")
        data["step"] = step_id
    if "missing_mode" in incoming:
        mode_id = str(incoming.get("missing_mode") or "")
        known = {item["id"] for item in writing_options()["missing_modes"]}
        if mode_id not in known:
            raise ValueError("请选择缺资料时怎么写")
        data["missing_mode"] = mode_id
    if "word_min" in incoming:
        data["word_min"] = _positive_int(incoming.get("word_min"), "最少字数")
    if "word_max" in incoming:
        data["word_max"] = _positive_int(incoming.get("word_max"), "最多字数")
    if "section_words" in incoming:
        data["section_words"] = _positive_int(incoming.get("section_words"), "每小节字数")
    if "word_repair" in incoming:
        data["word_repair"] = bool(incoming.get("word_repair"))
    if "source_mode" in incoming:
        mode_id = str(incoming.get("source_mode") or "")
        known = {item["id"] for item in writing_options()["source_modes"]}
        if mode_id not in known:
            raise ValueError("请选择旧方案怎么用")
        data["source_mode"] = mode_id
    if "knowledge_ids" in incoming:
        from app.library import known_ids

        raw_ids = incoming.get("knowledge_ids") or []
        if not isinstance(raw_ids, list):
            raise ValueError("请选择知识库文档")
        allowed = known_ids()
        data["knowledge_ids"] = [str(item) for item in raw_ids if str(item) in allowed]
    if "figure_mode" in incoming or "figure_layout" in incoming or "figure_ratio" in incoming:
        from app.figure import options as figure_options

        found = figure_options()
        if "figure_mode" in incoming:
            mode_id = str(incoming.get("figure_mode") or "")
            if mode_id not in {item["id"] for item in found["modes"]}:
                raise ValueError("请选择配图方式")
            data["figure_mode"] = mode_id
        if "figure_layout" in incoming:
            layout_id = str(incoming.get("figure_layout") or "")
            if layout_id not in {item["id"] for item in found["layouts"]}:
                raise ValueError("请选择配图位置")
            data["figure_layout"] = layout_id
        if "figure_ratio" in incoming:
            ratio = _positive_int(incoming.get("figure_ratio"), "配图比例")
            if ratio > 100:
                raise ValueError("配图比例请填 0 到 100")
            data["figure_ratio"] = ratio
    if "template_id" in incoming:
        from app.templates import public_templates

        template_id = str(incoming.get("template_id") or "")
        known = {item["id"] for item in public_templates()["items"]}
        if template_id not in known:
            raise ValueError("请选择导出版式")
        data["template_id"] = template_id
    save_project(data)
    return data


def delete_project(project_id: str) -> None:
    folder = _project_dir(project_id)
    if not folder.is_dir():
        raise KeyError("没有这份标书")
    for path in sorted(folder.rglob("*"), reverse=True):
        if path.is_file():
            path.unlink()
        elif path.is_dir():
            path.rmdir()
    folder.rmdir()


def add_file(project_id: str, file_name: str, raw: bytes, text: str) -> dict[str, Any]:
    data = get_project(project_id)
    file_id = uuid.uuid4().hex[:12]
    suffix = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    folder = _project_dir(project_id)
    (folder / "files").mkdir(parents=True, exist_ok=True)
    (folder / "text").mkdir(parents=True, exist_ok=True)
    (folder / "files" / f"{file_id}{suffix}").write_bytes(raw)
    (folder / "text" / f"{file_id}.txt").write_text(text, encoding="utf-8")
    record = {"id": file_id, "name": file_name, "suffix": suffix, "chars": len(text.strip())}
    files = list(data.get("files") or [])
    files.append(record)
    data["files"] = files
    save_project(data)
    return record


def add_source(project_id: str, file_name: str, raw: bytes, text: str) -> dict[str, Any]:
    """放上一份旧方案。已有目录和正文先留着，重新生成时才用它。"""

    data = get_project(project_id)
    if _source_locked(project_id, data):
        from app.config import phrase

        raise ValueError(phrase("source_locked"))
    folder = _project_dir(project_id) / "source"
    folder.mkdir(parents=True, exist_ok=True)
    for path in folder.glob("file.*"):
        path.unlink(missing_ok=True)
    suffix = "." + file_name.rsplit(".", 1)[-1].lower() if "." in file_name else ""
    (folder / f"file{suffix}").write_bytes(raw)
    (folder / "text.txt").write_text(text, encoding="utf-8")
    data["source"] = {"name": file_name, "chars": len(text.strip())}
    save_project(data)
    return public_project(data)


def remove_source(project_id: str) -> dict[str, Any]:
    data = get_project(project_id)
    if _source_locked(project_id, data):
        from app.config import phrase

        raise ValueError(phrase("source_locked"))
    folder = _project_dir(project_id) / "source"
    if folder.is_dir():
        for path in folder.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)
    data["source"] = {}
    save_project(data)
    return public_project(data)


def read_source_text(project_id: str) -> str:
    path = _project_dir(project_id) / "source" / "text.txt"
    if not path.is_file():
        return ""
    return path.read_text(encoding="utf-8")


def _public_source(raw: Any) -> dict[str, Any] | None:
    source = raw if isinstance(raw, dict) else {}
    name = str(source.get("name") or "")
    if not name:
        return None
    return {"name": name, "chars": _as_int(source.get("chars"))}


def _reject_locked_changes(project_id: str, data: dict[str, Any], incoming: dict[str, Any]) -> None:
    """正文开始后，只允许改导出版式和步骤。没改的项照常保存。"""

    if not _source_locked(project_id, data):
        return
    from app.config import phrase

    locked = False
    if "mode" in incoming and str(incoming.get("mode") or "") != str(data.get("mode") or ""):
        locked = True
    if "missing_mode" in incoming and str(incoming.get("missing_mode") or "") != str(data.get("missing_mode") or _default_missing()):
        locked = True
    if "anonymous" in incoming and bool(incoming.get("anonymous")) != bool(data.get("anonymous")):
        locked = True
    if "word_repair" in incoming and bool(incoming.get("word_repair")) != bool(data.get("word_repair")):
        locked = True
    if "source_mode" in incoming and str(incoming.get("source_mode") or "") != str(data.get("source_mode") or _default_source()):
        locked = True
    for key in ("word_min", "word_max", "section_words", "figure_ratio"):
        if key in incoming and _as_int(incoming.get(key)) != _as_int(data.get(key)):
            locked = True
    figure_now = {
        "figure_mode": str(data.get("figure_mode") or _default_figure("mode")),
        "figure_layout": str(data.get("figure_layout") or _default_figure("layout")),
    }
    for key, current in figure_now.items():
        if key in incoming and str(incoming.get(key) or "") != current:
            locked = True
    if "knowledge_ids" in incoming:
        old_ids = {str(item) for item in data.get("knowledge_ids") or []}
        new_ids = {str(item) for item in incoming.get("knowledge_ids") or []}
        if old_ids != new_ids:
            locked = True
    if locked:
        raise ValueError(phrase("settings_locked"))


def _source_locked(project_id: str, data: dict[str, Any]) -> bool:
    job = data.get("draft_job") if isinstance(data.get("draft_job"), dict) else {}
    if job.get("status") in ("running", "paused"):
        return True
    folder = _project_dir(project_id) / "drafts"
    return folder.is_dir() and any(folder.glob("*.json"))


def _default_source() -> str:
    modes = writing_options()["source_modes"]
    return str(modes[0]["id"]) if modes else ""


def _default_figure(key: str) -> str | int:
    from app.figure import options as figure_options

    found = figure_options()
    if key == "layout":
        return str(found.get("default_layout") or "")
    if key == "ratio":
        return int(found.get("default_ratio") or 0)
    return str(found.get("default_mode") or "")


def _default_template() -> str:
    from app.templates import default_id

    return default_id()


def delete_file(project_id: str, file_id: str) -> None:
    data = get_project(project_id)
    files = [item for item in data.get("files") or [] if item.get("id") != file_id]
    if len(files) == len(data.get("files") or []):
        raise KeyError("没有这个文件")
    data["files"] = files
    folder = _project_dir(project_id)
    for path in (folder / "files").glob(f"{file_id}.*"):
        path.unlink(missing_ok=True)
    text_path = folder / "text" / f"{file_id}.txt"
    text_path.unlink(missing_ok=True)
    save_project(data)


def project_text(project_id: str) -> str:
    """把已抽出的正文拼在一起，供解析使用。"""

    data = get_project(project_id)
    parts: list[str] = []
    folder = _project_dir(project_id) / "text"
    for item in data.get("files") or []:
        path = folder / f"{item.get('id')}.txt"
        if not path.is_file():
            continue
        body = path.read_text(encoding="utf-8").strip()
        if not body:
            continue
        parts.append(f"【{item.get('name') or '文件'}】\n{body}")
    return "\n\n".join(parts)


def save_result(project_id: str, item_id: str, result: dict[str, Any]) -> None:
    folder = _project_dir(project_id) / "parse"
    folder.mkdir(parents=True, exist_ok=True)
    result["updated_at"] = now_text()
    save_json(folder / f"{item_id}.json", result)


def list_results(project_id: str) -> list[dict[str, Any]]:
    get_project(project_id)
    folder = _project_dir(project_id) / "parse"
    if not folder.is_dir():
        return []
    items = []
    for path in sorted(folder.glob("*.json")):
        data = load_json(path)
        if data.get("id"):
            items.append(data)
    return items


def mark_interrupted() -> None:
    """程序重新打开时，上次没跑完的解析标成中断。"""

    from app.compose import interrupt_jobs
    from app.config import phrase

    root = _projects_dir()
    if not root.is_dir():
        return
    for child in root.iterdir():
        path = child / "project.json"
        data = load_json(path)
        parse = data.get("parse") if isinstance(data.get("parse"), dict) else None
        if not data.get("id"):
            continue
        changed = False
        if parse and parse.get("status") == "running":
            parse["status"] = "error"
            parse["message"] = phrase("interrupted")
            parse["current"] = ""
            data["parse"] = parse
            changed = True
        if interrupt_jobs(data):
            changed = True
        if changed:
            save_project(data)


def load_bidder() -> dict[str, str]:
    stored = load_json(data_path("bidder_file"))
    values = stored.get("values") if isinstance(stored.get("values"), dict) else {}
    result = {}
    for field in bidder_fields():
        result[field["id"]] = str(values.get(field["id"]) or "")
    return result


def save_bidder(incoming: dict[str, Any]) -> dict[str, str]:
    """保存投标人字段。资信库里的记录和图片不会被清掉。"""

    path = data_path("bidder_file")
    stored = load_json(path)
    values = stored.get("values") if isinstance(stored.get("values"), dict) else {}
    raw = incoming.get("values") if isinstance(incoming.get("values"), dict) else incoming
    for field in bidder_fields():
        values[field["id"]] = str(raw.get(field["id"]) or "").strip()
    stored["values"] = values
    save_json(path, stored)
    return {field["id"]: values[field["id"]] for field in bidder_fields()}


def read_file_text(project_id: str, file_id: str) -> dict[str, str]:
    """读出已经抽好的正文，给选择标书这一步预览。"""

    data = get_project(project_id)
    found = next((item for item in data.get("files") or [] if item.get("id") == file_id), None)
    if found is None:
        raise KeyError("没有这个文件")
    path = _project_dir(project_id) / "text" / f"{file_id}.txt"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    return {"id": file_id, "name": str(found.get("name") or ""), "text": text}


def _default_step() -> str:
    steps = flow_steps()
    return str(steps[0]["id"]) if steps else ""


def _default_missing() -> str:
    modes_found = writing_options()["missing_modes"]
    return str(modes_found[0]["id"]) if modes_found else ""


def _as_int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _positive_int(value: Any, label: str) -> int:
    try:
        number = int(value or 0)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}要填整数") from exc
    if number < 0:
        raise ValueError(f"{label}不能小于 0")
    return number


def upload_limit_bytes() -> int:
    return int(app_config().get("max_upload_mb") or 0) * 1024 * 1024


def _job(raw: Any) -> dict[str, str]:
    job = raw if isinstance(raw, dict) else {}
    return {
        "status": str(job.get("status") or "idle"),
        "message": str(job.get("message") or ""),
        "current": str(job.get("current") or ""),
    }


def clip_text(text: str) -> str:
    """送进模型前按配置截断。"""

    from app.config import phrase

    limit = int(app_config().get("prompt_chars") or 0)
    if limit > 0 and len(text) > limit:
        return text[:limit] + "\n\n" + phrase("truncated")
    return text


def load_outline(project_id: str) -> list[dict[str, Any]]:
    get_project(project_id)
    data = load_json(_project_dir(project_id) / "outline.json")
    nodes = data.get("nodes")
    return nodes if isinstance(nodes, list) else []


def save_outline(project_id: str, nodes: list[dict[str, Any]]) -> None:
    get_project(project_id)
    save_json(_project_dir(project_id) / "outline.json", {"nodes": nodes})


def load_facts(project_id: str) -> list[dict[str, str]]:
    get_project(project_id)
    data = load_json(_project_dir(project_id) / "facts.json")
    items = data.get("items")
    return items if isinstance(items, list) else []


def save_facts(project_id: str, items: list[dict[str, str]]) -> None:
    get_project(project_id)
    save_json(_project_dir(project_id) / "facts.json", {"items": items})


def list_drafts(project_id: str) -> list[dict[str, Any]]:
    get_project(project_id)
    folder = _project_dir(project_id) / "drafts"
    if not folder.is_dir():
        return []
    found = []
    for path in sorted(folder.glob("*.json")):
        data = load_json(path)
        if data.get("id"):
            found.append(data)
    return found


def save_draft(project_id: str, draft: dict[str, Any]) -> None:
    folder = _project_dir(project_id) / "drafts"
    folder.mkdir(parents=True, exist_ok=True)
    save_json(folder / f"{draft['id']}.json", draft)


def clear_drafts(project_id: str) -> None:
    folder = _project_dir(project_id) / "drafts"
    if folder.is_dir():
        for path in folder.glob("*.json"):
            path.unlink(missing_ok=True)
    figures = _project_dir(project_id) / "figures"
    if figures.is_dir():
        for path in figures.glob("*"):
            if path.is_file():
                path.unlink(missing_ok=True)


def figure_path(project_id: str, node_id: str) -> Path:
    """某一节配图的文件位置。"""

    safe = Path(str(node_id)).name
    if not safe or safe in {".", ".."}:
        raise ValueError("没有这一节")
    return _project_dir(project_id) / "figures" / f"{safe}.png"


def walk_leaves(nodes: list[dict[str, Any]]) -> list[tuple[dict[str, Any], int]]:
    """拿出没有子节的目录项，用来写正文。"""

    found: list[tuple[dict[str, Any], int]] = []

    def walk(items: list[dict[str, Any]], depth: int) -> None:
        for node in items:
            children = node.get("children") or []
            if children:
                walk(children, depth + 1)
            else:
                found.append((node, depth))

    walk(nodes, 1)
    return found


def export_path(project_id: str, file_name: str):
    safe = Path(file_name).name or "标书.docx"
    return _project_dir(project_id) / "export" / safe
