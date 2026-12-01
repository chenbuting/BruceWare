"""按配置给部分章节配图。画不出来时保留正文。"""

from __future__ import annotations

import base64
import io
import re
from typing import Any

import httpx
import yaml
from PIL import Image, ImageDraw, ImageFont

from app.config import CONFIG_DIR, fill_prompt, image_settings, phrase
from app.llm import complete
from app import store


def _raw() -> dict[str, Any]:
    loaded = yaml.safe_load((CONFIG_DIR / "figure.yaml").read_text(encoding="utf-8")) or {}
    return loaded if isinstance(loaded, dict) else {}


def options() -> dict[str, Any]:
    raw = _raw()
    return {
        "note": str(raw.get("note") or ""),
        "ratio_note": str(raw.get("ratio_note") or ""),
        "image_note": str(raw.get("image_note") or ""),
        "off_rule": str(raw.get("off_rule") or ""),
        "on_rule": str(raw.get("on_rule") or ""),
        "default_mode": str(raw.get("default_mode") or ""),
        "default_layout": str(raw.get("default_layout") or ""),
        "default_ratio": int(raw.get("default_ratio") or 0),
        "allow_content_modes": [str(item) for item in raw.get("allow_content_modes") or []],
        "allow_attrs": [str(item) for item in raw.get("allow_attrs") or []],
        "content_chars": int(raw.get("content_chars") or 0),
        "caption_prefix": str(raw.get("caption_prefix") or "图"),
        "modes": _rows(raw.get("modes")),
        "layouts": _rows(raw.get("layouts")),
        "draw": raw.get("draw") if isinstance(raw.get("draw"), dict) else {},
    }


def public_options() -> dict[str, Any]:
    """页面只需要名称和说明。"""

    found = options()
    return {
        "note": found["note"],
        "ratio_note": found["ratio_note"],
        "image_note": found["image_note"],
        "default_mode": found["default_mode"],
        "default_layout": found["default_layout"],
        "default_ratio": found["default_ratio"],
        "modes": found["modes"],
        "layouts": found["layouts"],
    }


def rule_for(project: dict[str, Any]) -> str:
    """告诉写正文的模型，这一节后面会不会有图。"""

    found = options()
    mode_id = str(project.get("figure_mode") or found["default_mode"])
    ratio = int(project.get("figure_ratio") or 0)
    if mode_id == "none" or ratio <= 0:
        return found["off_rule"]
    mode = next((item for item in found["modes"] if item["id"] == mode_id), None)
    layout_id = str(project.get("figure_layout") or found["default_layout"])
    layout = next((item for item in found["layouts"] if item["id"] == layout_id), None)
    text = found["on_rule"]
    text = text.replace("{{mode}}", str(mode["label"]) if mode else mode_id)
    return text.replace("{{layout}}", str(layout["label"]) if layout else layout_id)


def chosen_ids(project: dict[str, Any], nodes: list[dict[str, Any]]) -> set[str]:
    """按比例挑出可以配图的叶子节，位置均匀铺开。"""

    found = options()
    mode_id = str(project.get("figure_mode") or found["default_mode"])
    ratio = int(project.get("figure_ratio") or 0)
    if mode_id == "none" or ratio <= 0:
        return set()
    leaves = []
    for node, _depth in store.walk_leaves(nodes):
        if str(node.get("content_mode") or "") not in found["allow_content_modes"]:
            continue
        if str(node.get("attr") or "") not in found["allow_attrs"]:
            continue
        leaves.append(str(node.get("id") or ""))
    if not leaves:
        return set()
    step = max(1, round(100 / min(ratio, 100)))
    return {node_id for index, node_id in enumerate(leaves) if index % step == 0}


def build_figure(project: dict[str, Any], node: dict[str, Any], content: str) -> dict[str, str] | None:
    """生成这一节的图片。不该配、或模型跳过时返回空。"""

    project_id = str(project.get("id") or "")
    node_id = str(node.get("id") or "")
    if node_id not in chosen_ids(project, store.load_outline(project_id)):
        _remove(project_id, node_id)
        return None
    mode_id = str(project.get("figure_mode") or "")
    try:
        from app.catalog import read_prompt

        limit = options()["content_chars"]
        body = content.strip()
        if limit > 0 and len(body) > limit:
            body = body[:limit]
        raw = complete(
            fill_prompt(
                read_prompt("figure"),
                figure_mode=mode_id,
                title=str(node.get("title") or ""),
                content=body,
            )
        )
        data = _load_json(raw)
        if not isinstance(data, dict) or data.get("skip"):
            _remove(project_id, node_id)
            return None
        title = str(data.get("title") or node.get("title") or "").strip()
        if mode_id == "mermaid":
            png = draw_mermaid(str(data.get("mermaid") or ""), title)
        elif mode_id == "html":
            png = draw_table(data.get("rows"), title)
        elif mode_id == "ai":
            png = fetch_image(str(data.get("prompt") or title))
        else:
            _remove(project_id, node_id)
            return None
        path = store.figure_path(project_id, node_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(png)
        return {"kind": mode_id, "title": title, "error": "", "file": f"figures/{path.name}"}
    except Exception as exc:
        _remove(project_id, node_id)
        message = str(exc).strip() or phrase("figure_failed")
        return {"kind": mode_id, "title": "", "error": message, "file": ""}


def draw_mermaid(text: str, title: str) -> bytes:
    """把简单的 flowchart 画成图片。认不出结构就失败。"""

    labels, edges = _parse_flow(text)
    if not labels:
        raise ValueError(phrase("figure_failed"))
    return _boxes(list(labels.items()), edges, title)


def draw_table(rows: Any, title: str) -> bytes:
    """把模型给的表格画成图片。"""

    cleaned = []
    if isinstance(rows, list):
        for row in rows:
            if isinstance(row, list) and row:
                cleaned.append([str(cell) for cell in row])
    if len(cleaned) < 2:
        raise ValueError(phrase("figure_failed"))
    draw_cfg = options()["draw"]
    cleaned = cleaned[: int(draw_cfg.get("max_rows") or 8)]
    cols = max(len(row) for row in cleaned)
    cols = min(cols, int(draw_cfg.get("max_cols") or 4))
    cleaned = [row[:cols] + [""] * (cols - len(row)) for row in cleaned]
    width = int(draw_cfg.get("width") or 960)
    height = int(draw_cfg.get("height") or 540)
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = _font(22)
    top = 48
    draw.text((24, 16), title or "表格", fill="#1c1915", font=font)
    row_h = max(36, (height - top - 20) // len(cleaned))
    col_w = (width - 48) // cols
    for r, row in enumerate(cleaned):
        for c, cell in enumerate(row):
            x = 24 + c * col_w
            y = top + r * row_h
            draw.rectangle((x, y, x + col_w, y + row_h), outline="#1c1915")
            draw.text((x + 8, y + 8), cell[:18], fill="#1c1915", font=font)
    return _png(image)


def fetch_image(prompt_text: str) -> bytes:
    """调用单独配置的生图接口，再统一存成 PNG。"""

    cfg = image_settings()
    if not cfg["base_url"] or not cfg["api_key"] or not cfg["model"]:
        raise ValueError(phrase("no_image_model"))
    text = prompt_text.strip()
    if not text:
        raise ValueError(phrase("figure_failed"))
    url = cfg["base_url"].rstrip("/") + str(cfg["path"] or "")
    payload = {
        "model": cfg["model"],
        "prompt": text,
        "size": cfg["size"],
        "response_format": "b64_json",
    }
    headers = {"Authorization": f"Bearer {cfg['api_key']}"}
    timeout = httpx.Timeout(float(cfg["timeout_seconds"]), connect=20)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.post(url, headers=headers, json=payload)
    except httpx.HTTPError as exc:
        raise ValueError(phrase("figure_failed")) from exc
    if response.status_code >= 400:
        raise ValueError(phrase("figure_failed"))
    try:
        body = response.json()
        item = (body.get("data") or [])[0]
    except Exception as exc:
        raise ValueError(phrase("figure_failed")) from exc
    raw = b""
    if item.get("b64_json"):
        raw = base64.b64decode(item["b64_json"])
    elif item.get("url"):
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            raw = client.get(str(item["url"])).content
    if not raw:
        raise ValueError(phrase("figure_failed"))
    image = Image.open(io.BytesIO(raw)).convert("RGB")
    return _png(image)


def _parse_flow(text: str) -> tuple[dict[str, str], list[tuple[str, str]]]:
    body = text.strip()
    if body.startswith("```"):
        lines = body.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines)
    limit = int(options()["draw"].get("max_nodes") or 6)
    labels: dict[str, str] = {}
    edges: list[tuple[str, str]] = []
    pattern = re.compile(r"([^\s\[\]<>]+)\s*(?:\[([^\]]+)\])?\s*-->+\s*([^\s\[\]<>]+)\s*(?:\[([^\]]+)\])?")
    for line in body.splitlines():
        match = pattern.search(line.strip())
        if not match:
            continue
        left, left_label, right, right_label = match.groups()
        labels.setdefault(left, left_label or left)
        labels.setdefault(right, right_label or right)
        edges.append((left, right))
        if len(labels) >= limit:
            break
    kept = list(labels)[:limit]
    labels = {key: labels[key] for key in kept}
    edges = [(a, b) for a, b in edges if a in labels and b in labels]
    return labels, edges


def _boxes(nodes: list[tuple[str, str]], edges: list[tuple[str, str]], title: str) -> bytes:
    draw_cfg = options()["draw"]
    width = int(draw_cfg.get("width") or 960)
    height = int(draw_cfg.get("height") or 540)
    image = Image.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    font = _font(22)
    draw.text((24, 16), title or "流程图", fill="#1c1915", font=font)
    count = max(1, len(nodes))
    box_w = min(280, width - 80)
    box_h = 48
    gap = max(16, (height - 80 - count * box_h) // max(1, count))
    pos = {}
    for index, (key, label) in enumerate(nodes):
        x = (width - box_w) // 2
        y = 56 + index * (box_h + gap)
        pos[key] = (x, y, x + box_w, y + box_h)
        draw.rounded_rectangle(pos[key], radius=8, outline="#1c1915", width=2)
        draw.text((x + 12, y + 12), label[:16], fill="#1c1915", font=font)
    for left, right in edges:
        if left not in pos or right not in pos:
            continue
        ax = (pos[left][0] + pos[left][2]) // 2
        ay = pos[left][3]
        bx = (pos[right][0] + pos[right][2]) // 2
        by = pos[right][1]
        draw.line((ax, ay, bx, by), fill="#1c1915", width=2)
    return _png(image)


def _font(size: int):
    for item in options()["draw"].get("font_files") or []:
        try:
            return ImageFont.truetype(str(item), size)
        except OSError:
            continue
    return ImageFont.load_default()


def _png(image: Image.Image) -> bytes:
    buf = io.BytesIO()
    image.save(buf, format="PNG")
    return buf.getvalue()


def _load_json(raw: str) -> Any:
    import json

    body = raw.strip()
    if body.startswith("```"):
        lines = body.splitlines()[1:]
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
        raise ValueError("模型返回的格式不对") from exc


def _rows(raw: Any) -> list[dict[str, str]]:
    found = []
    for item in raw or []:
        if isinstance(item, dict) and item.get("id"):
            found.append({"id": str(item["id"]), "label": str(item.get("label") or item["id"])})
    return found


def _remove(project_id: str, node_id: str) -> None:
    path = store.figure_path(project_id, node_id)
    if path.is_file():
        path.unlink()
