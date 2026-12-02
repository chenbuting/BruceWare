"""按配置清单解析招标文件。进度写在项目里，关掉程序后再开能看到中断。"""

from __future__ import annotations

import json
import threading
from typing import Any

from app.catalog import parse_item
from app.config import app_config, fill_prompt, phrase
from app.llm import complete
from app import store


_lock = threading.Lock()
_running: set[str] = set()


def selected_parse_ids(mode_item_ids: list[str], requested: Any) -> list[str]:
    """没指定编号就解析这种写法的全部项。指定了就只留其中存在的项，方便失败后单张重试。"""

    allowed: list[str] = []
    for item_id in mode_item_ids:
        if item_id not in allowed:
            allowed.append(item_id)
    if requested is None:
        return allowed
    if not isinstance(requested, list):
        raise ValueError(phrase("parse_retry_bad"))
    picked: list[str] = []
    for item in requested:
        item_id = str(item or "").strip()
        if item_id in allowed and item_id not in picked:
            picked.append(item_id)
    return picked


def start_parse(project_id: str, item_ids: list[str]) -> dict[str, Any]:
    """开始解析。已经在跑就拒绝。只传入部分编号时，只重写这几项，其它结果留着。"""

    ids = [item_id for item_id in item_ids if parse_item(item_id)]
    if not ids:
        raise ValueError("请至少选择一项")
    project = store.get_project(project_id)
    if not str(store.project_text(project_id)).strip():
        raise ValueError(phrase("no_text"))
    with _lock:
        if project_id in _running:
            raise ValueError("这份标书正在解析")
        _running.add(project_id)
    project["parse"] = {
        "status": "running",
        "message": "",
        "current": ids[0],
        "item_ids": ids,
    }
    store.save_project(project)
    threading.Thread(target=_run, args=(project_id, ids), daemon=True).start()
    return store.public_project(project)


def _run(project_id: str, item_ids: list[str]) -> None:
    try:
        text = _clip(store.project_text(project_id))
        for item_id in item_ids:
            item = parse_item(item_id)
            if item is None:
                continue
            project = store.get_project(project_id)
            project["parse"]["current"] = item_id
            store.save_project(project)
            try:
                _run_one(project, item, text)
            except ValueError as exc:
                if str(exc) == phrase("no_model"):
                    raise
                store.save_result(
                    project_id,
                    item_id,
                    {
                        "id": item_id,
                        "label": item.get("label") or item_id,
                        "output": item.get("output") or "markdown",
                        "status": "error",
                        "content": "",
                        "error": str(exc),
                        "data": None,
                    },
                )
        project = store.get_project(project_id)
        project["parse"]["status"] = "done"
        project["parse"]["current"] = ""
        project["parse"]["message"] = ""
        store.save_project(project)
    except Exception as exc:
        project = store.get_project(project_id)
        project["parse"]["status"] = "error"
        project["parse"]["current"] = ""
        project["parse"]["message"] = str(exc)
        store.save_project(project)
    finally:
        with _lock:
            _running.discard(project_id)


def _clip(text: str) -> str:
    limit = int(app_config().get("prompt_chars") or 0)
    if limit > 0 and len(text) > limit:
        return text[:limit] + "\n\n" + phrase("truncated")
    return text


def _run_one(project: dict[str, Any], item: dict[str, Any], text: str) -> None:
    prompt = fill_prompt(str(item.get("prompt") or ""), text=text)
    if not prompt.strip():
        raise ValueError(f"{item.get('label') or item['id']} 没有提示词")
    content = complete(prompt)
    result: dict[str, Any] = {
        "id": item["id"],
        "label": item.get("label") or item["id"],
        "output": item.get("output") or "markdown",
        "status": "success",
        "content": content,
        "error": "",
        "data": None,
    }
    if result["output"] == "json":
        try:
            result["data"] = _load_json_text(content)
        except ValueError as exc:
            result["status"] = "error"
            result["error"] = str(exc)
    store.save_result(str(project["id"]), item["id"], result)
    _apply_project_field(project, item, result.get("data"))


def _apply_project_field(project: dict[str, Any], item: dict[str, Any], data: Any) -> None:
    """配置里声明了 project_field 时，把解析出的名称列表写回项目。"""

    field = str(item.get("project_field") or "")
    if not field or not isinstance(data, dict):
        return
    list_key = str(item.get("result_list") or field)
    label_key = str(item.get("result_label") or "name")
    rows = data.get(list_key)
    if not isinstance(rows, list):
        return
    values: list[str] = []
    for row in rows:
        if isinstance(row, dict):
            name = str(row.get(label_key) or "").strip()
        else:
            name = str(row or "").strip()
        if name and name not in values:
            values.append(name)
    project[field] = values
    if field == str(app_config().get("section_field") or ""):
        current = str(project.get("section_name") or "")
        if current not in values:
            project["section_name"] = values[0] if len(values) == 1 else ""
    store.save_project(project)


def _load_json_text(raw: str) -> Any:
    body = raw.strip()
    if body.startswith("```"):
        lines = body.splitlines()
        lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    start = body.find("{")
    end = body.rfind("}")
    if start >= 0 and end > start:
        body = body[start : end + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError("这项需要 JSON，模型返回的格式不对") from exc
