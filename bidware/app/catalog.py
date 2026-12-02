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
    source_modes = []
    for item in raw.get("source_modes") or []:
        if not isinstance(item, dict):
            continue
        mode_id = str(item.get("id") or "").strip()
        if not mode_id:
            continue
        source_modes.append(
            {
                "id": mode_id,
                "label": str(item.get("label") or mode_id),
                "use_file": bool(item.get("use_file")),
                "outline_rule": str(item.get("outline_rule") or ""),
                "section_rule": str(item.get("section_rule") or ""),
            }
        )
    empty = raw.get("source_empty") if isinstance(raw.get("source_empty"), dict) else {}
    return {
        "later_note": str(raw.get("later_note") or ""),
        "missing_modes": modes_found,
        "source_modes": source_modes,
        "source_note": str(raw.get("source_note") or ""),
        "source_empty": {
            "outline_rule": str(empty.get("outline_rule") or ""),
            "section_rule": str(empty.get("section_rule") or ""),
        },
        "section_words_note": str(raw.get("section_words_note") or ""),
        "word_empty": str(raw.get("word_empty") or ""),
        "word_min_only": str(raw.get("word_min_only") or ""),
        "word_max_only": str(raw.get("word_max_only") or ""),
        "word_both": str(raw.get("word_both") or ""),
        "section_words_rule": str(raw.get("section_words_rule") or ""),
        "section_chars": str(raw.get("section_chars") or ""),
        "rewrite_empty": str(raw.get("rewrite_empty") or ""),
        "rewrite_chars": int(raw.get("rewrite_chars") or 0),
        "repair_note": str(raw.get("repair_note") or ""),
        "repair_short": str(raw.get("repair_short") or ""),
        "repair_ratio": int(raw.get("repair_ratio") or 0),
        "settings_lock_note": str(raw.get("settings_lock_note") or ""),
    }


def bidder_fields() -> list[dict[str, str]]:
    raw = _load(CONFIG_DIR / "bidder-fields.yaml")
    fields = []
    for item in raw.get("fields") or []:
        if not isinstance(item, dict):
            continue
        field_id = str(item.get("id") or "").strip()
        if not field_id:
            continue
        fields.append(
            {
                "id": field_id,
                "label": str(item.get("label") or field_id),
                "multiline": bool(item.get("multiline")),
            }
        )
    return fields


def credential_options() -> dict[str, Any]:
    """资信库分类。基本信息沿用投标人字段，再加配置里的其余项。"""

    raw = _load(CONFIG_DIR / "credential.yaml")
    sections = []
    for item in raw.get("sections") or []:
        if not isinstance(item, dict):
            continue
        section_id = str(item.get("id") or "").strip()
        if not section_id:
            continue
        fields = bidder_fields() if item.get("include_bidder") else []
        fields = fields + _field_rows(item.get("fields"))
        sections.append(
            {
                "id": section_id,
                "label": str(item.get("label") or section_id),
                "kind": str(item.get("kind") or "fields"),
                "hint": str(item.get("hint") or ""),
                "images": bool(item.get("images")),
                "prompt": bool(item.get("prompt", True)),
                "fields": fields,
            }
        )
    return {
        "sections": sections,
        "image_suffixes": [str(item).lower() for item in raw.get("image_suffixes") or []],
        "empty_text": str(raw.get("empty_text") or ""),
        "anonymous_text": str(raw.get("anonymous_text") or ""),
        "image_note": str(raw.get("image_note") or ""),
    }


def _field_rows(raw: Any) -> list[dict[str, Any]]:
    found = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        field_id = str(item.get("id") or "").strip()
        if not field_id:
            continue
        found.append(
            {
                "id": field_id,
                "label": str(item.get("label") or field_id),
                "multiline": bool(item.get("multiline")),
            }
        )
    return found


def _outline_config() -> dict[str, Any]:
    return _load(CONFIG_DIR / "outline.yaml")


def outline_attrs() -> list[dict[str, str]]:
    """目录属性，例如技术、报价。"""

    return _named_rows(_outline_config().get("attrs"))


def content_modes() -> list[dict[str, Any]]:
    """每一节怎么写。generate 为真才调用模型。"""

    found = []
    for item in _outline_config().get("content_modes") or []:
        if not isinstance(item, dict):
            continue
        mode_id = str(item.get("id") or "").strip()
        if not mode_id:
            continue
        found.append(
            {
                "id": mode_id,
                "label": str(item.get("label") or mode_id),
                "generate": bool(item.get("generate")),
                "template": str(item.get("template") or ""),
            }
        )
    return found


def anonymous_attr() -> str:
    return str(_outline_config().get("anonymous_attr") or "")


def read_prompt(name: str) -> str:
    """按 outline.yaml 里的文件名读提示词。"""

    prompts = _outline_config().get("prompts") or {}
    relative = str(prompts.get(name) or "")
    if not relative:
        raise ValueError("没有这项提示词")
    return (CONFIG_DIR / relative).read_text(encoding="utf-8")


def export_style() -> dict[str, Any]:
    return _load(CONFIG_DIR / "export.yaml")


def _named_rows(raw: Any, extra: tuple[str, ...] = ()) -> list[dict[str, str]]:
    found = []
    for item in raw or []:
        if not isinstance(item, dict):
            continue
        row_id = str(item.get("id") or "").strip()
        if not row_id:
            continue
        row = {"id": row_id, "label": str(item.get("label") or row_id)}
        for key in extra:
            row[key] = str(item.get(key) or "")
        found.append(row)
    return found


def duplicate_options() -> dict[str, Any]:
    """查重页面用的角色、维度和比较规则。"""

    raw = _load(CONFIG_DIR / "duplicate.yaml")
    return {
        "min_bid_files": int(raw.get("min_bid_files") or 0),
        "compare_role": str(raw.get("compare_role") or ""),
        "source_role": str(raw.get("source_role") or ""),
        "min_chars": int(raw.get("min_chars") or 0),
        "max_hits": int(raw.get("max_hits") or 0),
        "ignore_values": [str(item) for item in raw.get("ignore_values") or []],
        "roles": _named_rows(raw.get("roles"), extra=("hint",)),
        "dimensions": _named_rows(raw.get("dimensions")),
        "heading_prefixes": [str(item) for item in raw.get("heading_prefixes") or []],
        "meta_fields": _named_rows(raw.get("meta_fields"), extra=("docx", "pdf")),
        "export_name": str(raw.get("export_name") or "查重结果.csv"),
        "export_columns": _named_rows(raw.get("export_columns")),
    }


def reject_options() -> dict[str, Any]:
    """废标项检查的步骤、检查种类和提示词路径。"""

    raw = _load(CONFIG_DIR / "reject.yaml")
    checks = []
    for item in raw.get("checks") or []:
        if not isinstance(item, dict):
            continue
        check_id = str(item.get("id") or "").strip()
        if not check_id:
            continue
        checks.append(
            {
                "id": check_id,
                "label": str(item.get("label") or check_id),
                "enabled": bool(item.get("enabled", True)),
                "needs_items": bool(item.get("needs_items")),
                "prompt": str(item.get("prompt") or ""),
            }
        )
    return {
        "tender_role": str(raw.get("tender_role") or ""),
        "bid_role": str(raw.get("bid_role") or ""),
        "min_tender_files": int(raw.get("min_tender_files") or 0),
        "min_bid_files": int(raw.get("min_bid_files") or 0),
        "steps": _named_rows(raw.get("steps"), extra=("view",)),
        "roles": _named_rows(raw.get("roles"), extra=("hint",)),
        "checks": checks,
        "extract_prompt": str(raw.get("extract_prompt") or ""),
        "export_name": str(raw.get("export_name") or "废标项检查.csv"),
        "export_columns": _named_rows(raw.get("export_columns")),
    }


def public_item(item: dict[str, Any]) -> dict[str, Any]:
    """给页面的解析项，不带提示词。"""

    return {
        "id": item["id"],
        "label": item["label"],
        "description": item["description"],
        "output": item["output"],
    }
