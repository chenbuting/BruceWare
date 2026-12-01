"""读取写法、解析项和投标人字段。改清单只改 config，不改这里。"""

from __future__ import annotations

from typing import Any

import yaml

from app.config import CONFIG_DIR


def _load(path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"配置格式不对：{path.name}")
    return raw


def parse_items() -> list[dict[str, Any]]:
    """config/parse-items 里每一个文件是一项。"""

    folder = CONFIG_DIR / "parse-items"
    items: list[dict[str, Any]] = []
    if not folder.is_dir():
        return items
    for path in sorted(folder.glob("*.yaml")):
        raw = _load(path)
        item_id = str(raw.get("id") or path.stem).strip()
        if not item_id:
            continue
        raw["id"] = item_id
        raw["label"] = str(raw.get("label") or item_id)
        raw["description"] = str(raw.get("description") or "")
        raw["output"] = str(raw.get("output") or "markdown")
        raw["prompt"] = str(raw.get("prompt") or "")
        items.append(raw)
    return items


def parse_item(item_id: str) -> dict[str, Any] | None:
    for item in parse_items():
        if item["id"] == item_id:
            return item
    return None


def modes() -> list[dict[str, Any]]:
    raw = _load(CONFIG_DIR / "modes.yaml")
    found = []
    for item in raw.get("modes") or []:
        if not isinstance(item, dict):
            continue
        mode_id = str(item.get("id") or "").strip()
        if not mode_id:
            continue
        found.append(
            {
                "id": mode_id,
                "label": str(item.get("label") or mode_id),
                "items": [str(x) for x in item.get("items") or []],
                "optional": [str(x) for x in item.get("optional") or []],
            }
        )
    return found


def mode_by_id(mode_id: str) -> dict[str, Any] | None:
    for item in modes():
        if item["id"] == mode_id:
            return item
    return None


def flow_steps() -> list[dict[str, Any]]:
    """页面上的步骤。改顺序只改 config/steps.yaml。"""

    raw = _load(CONFIG_DIR / "steps.yaml")
    found = []
    for item in raw.get("steps") or []:
        if not isinstance(item, dict):
            continue
        step_id = str(item.get("id") or "").strip()
        if not step_id:
            continue
        found.append(
            {
                "id": step_id,
                "label": str(item.get("label") or step_id),
                "view": str(item.get("view") or "pending"),
                "ready": bool(item.get("ready")),
                "pending": str(item.get("pending") or ""),
            }
        )
    return found


def step_by_id(step_id: str) -> dict[str, Any] | None:
    for item in flow_steps():
        if item["id"] == step_id:
            return item
    return None


def writing_options() -> dict[str, Any]:
    """缺资料时怎么写，以及设置页上的说明。"""

    raw = _load(CONFIG_DIR / "writing.yaml")
    modes_found = []
    for item in raw.get("missing_modes") or []:
        if not isinstance(item, dict):
            continue
        mode_id = str(item.get("id") or "").strip()
        if not mode_id:
            continue
        modes_found.append(
            {
                "id": mode_id,
                "label": str(item.get("label") or mode_id),
                "description": str(item.get("description") or ""),
            }
        )
    return {"later_note": str(raw.get("later_note") or ""), "missing_modes": modes_found}


def bidder_fields() -> list[dict[str, str]]:
    raw = _load(CONFIG_DIR / "bidder-fields.yaml")
    fields = []
    for item in raw.get("fields") or []:
        if not isinstance(item, dict):
            continue
        field_id = str(item.get("id") or "").strip()
        if not field_id:
            continue
        fields.append({"id": field_id, "label": str(item.get("label") or field_id)})
    return fields


def public_item(item: dict[str, Any]) -> dict[str, Any]:
    """给页面的解析项，不带提示词。"""

    return {
        "id": item["id"],
        "label": item["label"],
        "description": item["description"],
        "output": item["output"],
    }
