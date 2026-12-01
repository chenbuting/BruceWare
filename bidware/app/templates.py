"""导出用的版式。系统模板来自配置，我的模板存在 data 里。"""

from __future__ import annotations

import uuid
from typing import Any

import yaml

from app.catalog import export_style
from app.config import CONFIG_DIR, data_path, load_json, phrase, save_json


def _raw() -> dict[str, Any]:
    loaded = yaml.safe_load((CONFIG_DIR / "templates.yaml").read_text(encoding="utf-8")) or {}
    return loaded if isinstance(loaded, dict) else {}


def default_id() -> str:
    return str(_raw().get("default_id") or "")


def _pages() -> list[dict[str, Any]]:
    found = []
    for item in _raw().get("pages") or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        found.append(
            {
                "id": str(item["id"]),
                "label": str(item.get("label") or item["id"]),
                "width_mm": _number(item.get("width_mm"), 210),
                "height_mm": _number(item.get("height_mm"), 297),
            }
        )
    return found


def _clean(item: dict[str, Any], preset: bool) -> dict[str, Any]:
    headings = item.get("heading_sizes_pt") or []
    if not isinstance(headings, list):
        headings = []
    return {
        "id": str(item.get("id") or ""),
        "label": str(item.get("label") or ""),
        "preset": preset,
        "page": str(item.get("page") or "a4"),
        "landscape": bool(item.get("landscape")),
        "margin_mm": _number(item.get("margin_mm"), 25),
        "font_name": str(item.get("font_name") or ""),
        "body_size_pt": _number(item.get("body_size_pt"), 12),
        "heading_sizes_pt": [_number(size, 12) for size in headings],
        "header": str(item.get("header") or ""),
        "footer": str(item.get("footer") or ""),
        "file_name": str(item.get("file_name") or "标书.docx"),
        "image_width_cm": _number(item.get("image_width_cm"), 14),
        "side_image_width_cm": _number(item.get("side_image_width_cm"), 6),
    }


def _user_items() -> list[dict[str, Any]]:
    stored = load_json(data_path("templates_file"))
    items = stored.get("items") if isinstance(stored.get("items"), list) else []
    return [item for item in items if isinstance(item, dict)]


def _save_users(items: list[dict[str, Any]]) -> None:
    save_json(data_path("templates_file"), {"items": items})


def public_templates() -> dict[str, Any]:
    raw = _raw()
    presets = [_clean(item, True) for item in raw.get("presets") or [] if isinstance(item, dict)]
    users = [_clean(item, False) for item in _user_items()]
    return {"note": str(raw.get("note") or ""), "pages": _pages(), "items": presets + users}


def copy_template(template_id: str, label: str) -> dict[str, Any]:
    """复制一份系统模板或我的模板，复制后才能改。"""

    found = _find(template_id)
    if found is None:
        raise KeyError("没有这个模板")
    title = label.strip() or f"{found['label']} 副本"
    copied = dict(found)
    copied["id"] = "u" + uuid.uuid4().hex[:8]
    copied["label"] = title
    copied.pop("preset", None)
    items = _user_items()
    items.append(copied)
    _save_users(items)
    return public_templates()


def save_template(template_id: str, incoming: dict[str, Any]) -> dict[str, Any]:
    if _is_preset(template_id):
        raise ValueError(phrase("template_locked"))
    items = _user_items()
    found = next((item for item in items if str(item.get("id") or "") == template_id), None)
    if found is None:
        raise KeyError("没有这个模板")
    pages = {item["id"] for item in _pages()}
    page = str(incoming.get("page") or found.get("page") or "")
    if page not in pages:
        raise ValueError("请选择纸张")
    label = str(incoming.get("label") or "").strip()
    if not label:
        raise ValueError("请填写模板名称")
    headings = incoming.get("heading_sizes_pt")
    if isinstance(headings, str):
        headings = [part.strip() for part in headings.split(",") if part.strip()]
    if not isinstance(headings, list) or not headings:
        raise ValueError("标题字号请用逗号分开，例如 18,16,14")
    found.update(
        {
            "label": label,
            "page": page,
            "landscape": bool(incoming.get("landscape")),
            "margin_mm": _positive(incoming.get("margin_mm"), "页边距"),
            "font_name": str(incoming.get("font_name") or "").strip() or str(found.get("font_name") or ""),
            "body_size_pt": _positive(incoming.get("body_size_pt"), "正文字号"),
            "heading_sizes_pt": [_positive(item, "标题字号") for item in headings],
            "header": str(incoming.get("header") or ""),
            "footer": str(incoming.get("footer") or ""),
        }
    )
    _save_users(items)
    return public_templates()


def delete_template(template_id: str) -> dict[str, Any]:
    if _is_preset(template_id):
        raise ValueError(phrase("template_locked"))
    items = [item for item in _user_items() if str(item.get("id") or "") != template_id]
    if len(items) == len(_user_items()):
        raise KeyError("没有这个模板")
    _save_users(items)
    return public_templates()


def resolve(template_id: str) -> dict[str, Any]:
    """得到导出时真正用的页面尺寸和字体。找不到就用默认模板。"""

    found = _find(template_id) or _find(default_id())
    if found is None:
        style = export_style()
        return {
            "font_name": str(style.get("font_name") or ""),
            "body_size_pt": _number(style.get("body_size_pt"), 12),
            "heading_sizes_pt": [int(item) for item in style.get("heading_sizes_pt") or [18, 16, 14]],
            "file_name": str(style.get("file_name") or "标书.docx"),
            "page_width_mm": 210,
            "page_height_mm": 297,
            "margin_mm": 25,
            "header": "",
            "footer": "",
            "image_width_cm": 14,
            "side_image_width_cm": 6,
        }
    page = next((item for item in _pages() if item["id"] == found["page"]), None)
    width = page["width_mm"] if page else 210
    height = page["height_mm"] if page else 297
    if found["landscape"]:
        width, height = height, width
    found = dict(found)
    found["page_width_mm"] = width
    found["page_height_mm"] = height
    return found


def _find(template_id: str) -> dict[str, Any] | None:
    for item in public_templates()["items"]:
        if item["id"] == template_id:
            return item
    return None


def _is_preset(template_id: str) -> bool:
    raw = _raw()
    return any(str(item.get("id") or "") == template_id for item in raw.get("presets") or [] if isinstance(item, dict))


def _number(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _positive(value: Any, label: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label}要填整数") from exc
    if number <= 0:
        raise ValueError(f"{label}要大于 0")
    return number
