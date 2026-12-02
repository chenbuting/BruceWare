"""资信库。一家公司的资料，存在程序自己的 data 里，不放进某一份标书。"""

from __future__ import annotations

import uuid
from typing import Any

from app.catalog import credential_options
from app.config import data_path, load_json, save_json


def _file():
    return data_path("bidder_file")


def _image_dir():
    path = data_path("credential_dir")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _load() -> dict[str, Any]:
    stored = load_json(_file())
    values = stored.get("values") if isinstance(stored.get("values"), dict) else {}
    records = stored.get("records") if isinstance(stored.get("records"), dict) else {}
    watermark = stored.get("watermark") if isinstance(stored.get("watermark"), dict) else {}
    return {"values": values, "records": records, "watermark": watermark}


def _save(data: dict[str, Any]) -> None:
    stored = load_json(_file())
    stored["values"] = data.get("values") or {}
    stored["records"] = data.get("records") or {}
    stored["watermark"] = data.get("watermark") or {}
    save_json(_file(), stored)


def _section(section_id: str) -> dict[str, Any] | None:
    for item in credential_options()["sections"]:
        if item["id"] == section_id:
            return item
    return None


def prompt_text(hide_names: bool = False) -> str:
    """收成一段文字，给目录、事实和正文用。图片不放进去。"""

    from app.store import clip_text

    options = credential_options()
    if hide_names:
        return str(options.get("anonymous_text") or "")
    data = _load()
    chunks = []
    for section in options["sections"]:
        if not section.get("prompt"):
            continue
        if section["kind"] == "fields":
            lines = []
            for field in section["fields"]:
                value = str(data["values"].get(field["id"]) or "").strip()
                if value:
                    lines.append(f"{field['label']}：{value}")
            if lines:
                chunks.append(f"【{section['label']}】\n" + "\n".join(lines))
        elif section["kind"] == "records":
            lines = []
            for row in _rows(data, section["id"]):
                values = row.get("values") if isinstance(row.get("values"), dict) else {}
                parts = []
                for field in section["fields"]:
                    value = str(values.get(field["id"]) or "").strip()
                    if value:
                        parts.append(f"{field['label']}：{value}")
                if not parts:
                    continue
                if row.get("images"):
                    parts.append(str(options.get("image_note") or ""))
                lines.append("；".join(part for part in parts if part))
            if lines:
                chunks.append(f"【{section['label']}】\n" + "\n".join(lines))
    if not chunks:
        return str(options.get("empty_text") or "")
    return clip_text("\n\n".join(chunks))


def public_library() -> dict[str, Any]:
    """给页面的资信库。图片只给编号和文件名。"""

    options = credential_options()
    data = _load()
    values = {}
    for section in options["sections"]:
        if section["kind"] != "fields":
            continue
        for field in section["fields"]:
            values[field["id"]] = str(data["values"].get(field["id"]) or "")
    watermark = {
        "enabled": bool(data["watermark"].get("enabled")),
        "content": str(data["watermark"].get("content") or data["values"].get("content") or ""),
    }
    records = {}
    for section in options["sections"]:
        if section["kind"] != "records":
            continue
        rows = data["records"].get(section["id"])
        records[section["id"]] = rows if isinstance(rows, list) else []
    sections = []
    for section in options["sections"]:
        sections.append(
            {
                "id": section["id"],
                "label": section["label"],
                "kind": section["kind"],
                "hint": section["hint"],
                "images": section["images"],
                "fields": section["fields"],
            }
        )
    return {
        "sections": sections,
        "values": values,
        "records": records,
        "watermark": watermark,
        "image_suffixes": options["image_suffixes"],
    }


def save_values(section_id: str, incoming: dict[str, Any]) -> dict[str, Any]:
    """保存某一类里的单值字段，例如基本信息或财务。"""

    section = _need_section(section_id, "fields")
    data = _load()
    raw = incoming.get("values") if isinstance(incoming.get("values"), dict) else {}
    for field in section["fields"]:
        data["values"][field["id"]] = str(raw.get(field["id"]) or "").strip()
    _save(data)
    return public_library()


def save_watermark(incoming: dict[str, Any]) -> dict[str, Any]:
    """只记住水印开关和文字，不改已经上传的图片。"""

    _need_section("watermark", "watermark")
    data = _load()
    data["watermark"] = {
        "enabled": bool(incoming.get("enabled")),
        "content": str(incoming.get("content") or "").strip(),
    }
    _save(data)
    return public_library()


def save_record(section_id: str, record_id: str, incoming: dict[str, Any]) -> dict[str, Any]:
    """新增或修改一条资质、员工、业绩或其他资料。"""

    section = _need_section(section_id, "records")
    data = _load()
    rows = _rows(data, section_id)
    values = {}
    raw = incoming.get("values") if isinstance(incoming.get("values"), dict) else {}
    for field in section["fields"]:
        values[field["id"]] = str(raw.get(field["id"]) or "").strip()
    if not any(values.values()):
        raise ValueError("请至少填一项")
    if record_id:
        found = next((item for item in rows if item.get("id") == record_id), None)
        if found is None:
            raise KeyError("没有这条资料")
        found["values"] = values
    else:
        rows.append({"id": uuid.uuid4().hex[:12], "values": values, "images": []})
    data["records"][section_id] = rows
    _save(data)
    return public_library()


def delete_record(section_id: str, record_id: str) -> dict[str, Any]:
    section = _need_section(section_id, "records")
    data = _load()
    rows = _rows(data, section["id"])
    kept = []
    target = None
    for item in rows:
        if item.get("id") == record_id:
            target = item
        else:
            kept.append(item)
    if target is None:
        raise KeyError("没有这条资料")
    for image in target.get("images") or []:
        _image_path(str(image.get("id") or "")).unlink(missing_ok=True)
    data["records"][section_id] = kept
    _save(data)
    return public_library()


def add_image(section_id: str, record_id: str, file_name: str, raw: bytes) -> dict[str, Any]:
    """给一条资料加上图片。"""

    section = _need_section(section_id, "records")
    if not section["images"]:
        raise ValueError("这一类不能上传图片")
    suffix = _suffix(file_name)
    if suffix not in set(credential_options()["image_suffixes"]):
        raise ValueError("只能上传图片：" + "、".join(credential_options()["image_suffixes"]))
    data = _load()
    record = next((item for item in _rows(data, section_id) if item.get("id") == record_id), None)
    if record is None:
        raise KeyError("没有这条资料")
    image_id = uuid.uuid4().hex[:12]
    _image_dir().joinpath(image_id + suffix).write_bytes(raw)
    images = record.get("images") if isinstance(record.get("images"), list) else []
    images.append({"id": image_id, "name": file_name, "suffix": suffix})
    record["images"] = images
    _save(data)
    return public_library()


def delete_image(image_id: str) -> dict[str, Any]:
    data = _load()
    found = False
    for rows in data["records"].values():
        if not isinstance(rows, list):
            continue
        for record in rows:
            images = record.get("images") if isinstance(record.get("images"), list) else []
            kept = [item for item in images if item.get("id") != image_id]
            if len(kept) != len(images):
                suffix = next(item.get("suffix") for item in images if item.get("id") == image_id)
                _image_path(image_id, str(suffix or "")).unlink(missing_ok=True)
                record["images"] = kept
                found = True
    if not found:
        raise KeyError("没有这张图片")
    _save(data)
    return public_library()


def image_file(image_id: str):
    """找到图片文件，供页面显示。"""

    if not image_id.isalnum():
        raise KeyError("没有这张图片")
    data = _load()
    for rows in data["records"].values():
        if not isinstance(rows, list):
            continue
        for record in rows:
            for image in record.get("images") or []:
                if image.get("id") == image_id:
                    path = _image_path(image_id, str(image.get("suffix") or ""))
                    if not path.is_file():
                        raise KeyError("没有这张图片")
                    return path
    raise KeyError("没有这张图片")


def _need_section(section_id: str, kind: str) -> dict[str, Any]:
    section = _section(section_id)
    if section is None or section["kind"] != kind:
        raise ValueError("没有这一类")
    return section


def _rows(data: dict[str, Any], section_id: str) -> list[dict[str, Any]]:
    rows = data["records"].get(section_id)
    return rows if isinstance(rows, list) else []


def _suffix(file_name: str) -> str:
    dot = file_name.rfind(".")
    if dot < 0:
        return ""
    return file_name[dot:].lower()


def _image_path(image_id: str, suffix: str = ""):
    if suffix:
        return _image_dir() / f"{image_id}{suffix}"
    matches = list(_image_dir().glob(image_id + ".*"))
    return matches[0] if matches else _image_dir() / image_id
