"""废标项检查。先从招标文件抽检查项，再按配置里的检查种类看投标文件。"""

from __future__ import annotations

import csv
import io
import json
import threading
import uuid
from typing import Any

from app.catalog import reject_options
from app.config import CONFIG_DIR, data_path, fill_prompt, load_json, phrase, save_json
from app.extract import extract_text
from app.llm import complete
from app import store

_lock = threading.Lock()
_running = False


def _dir():
    path = data_path("reject_dir")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _check_path():
    return _dir() / "check.json"


def _file_path(file_id: str):
    return _dir() / "files" / file_id


def _load() -> dict[str, Any]:
    data = load_json(_check_path())
    options = reject_options()
    data.setdefault("status", "idle")
    data.setdefault("message", "")
    data.setdefault("step", options["steps"][0]["id"] if options["steps"] else "")
    data.setdefault("files", [])
    data.setdefault("items", [])
    data.setdefault("findings", [])
    saved = {item.get("id"): bool(item.get("enabled")) for item in data.get("checks") or [] if isinstance(item, dict)}
    data["checks"] = [
        {"id": item["id"], "enabled": saved.get(item["id"], item["enabled"])} for item in options["checks"]
    ]
    return data


def _save(data: dict[str, Any]) -> None:
    save_json(
        _check_path(),
        {
            "status": data.get("status") or "idle",
            "message": data.get("message") or "",
            "step": data.get("step") or "",
            "files": data.get("files") or [],
            "items": data.get("items") or [],
            "checks": data.get("checks") or [],
            "findings": data.get("findings") or [],
        },
    )


def public_check() -> dict[str, Any]:
    """给页面的检查状态。不带文件正文和提示词。"""

    options = reject_options()
    data = _load()
    labels = {item["id"]: item for item in options["checks"]}
    checks = []
    for item in data.get("checks") or []:
        known = labels.get(item.get("id"))
        if not known:
            continue
        checks.append(
            {
                "id": known["id"],
                "label": known["label"],
                "enabled": bool(item.get("enabled")),
                "needs_items": known["needs_items"],
            }
        )
    return {
        "status": data.get("status") or "idle",
        "message": data.get("message") or "",
        "step": data.get("step") or "",
        "steps": options["steps"],
        "roles": options["roles"],
        "files": [
            {
                "id": item.get("id") or "",
                "name": item.get("name") or "",
                "role": item.get("role") or "",
                "chars": item.get("chars") or 0,
            }
            for item in data.get("files") or []
        ],
        "items": data.get("items") or [],
        "checks": checks,
        "findings": data.get("findings") or [],
        "tender_role": options["tender_role"],
        "bid_role": options["bid_role"],
        "min_tender_files": options["min_tender_files"],
        "min_bid_files": options["min_bid_files"],
    }


def add_file(role_id: str, file_name: str, raw: bytes, text: str) -> dict[str, Any]:
    """放进一次检查。换了文件就清掉检查项和结果。"""

    if _busy():
        raise ValueError(phrase("reject_busy"))
    if not any(item["id"] == role_id for item in reject_options()["roles"]):
        raise ValueError("没有这种文件")
    data = _load()
    file_id = uuid.uuid4().hex[:12]
    (_dir() / "files").mkdir(parents=True, exist_ok=True)
    _file_path(file_id).write_bytes(raw)
    data["files"].append({"id": file_id, "name": file_name, "role": role_id, "chars": len(text)})
    _mark_stale(data)
    _save(data)
    return public_check()


def remove_file(file_id: str) -> dict[str, Any]:
    if _busy():
        raise ValueError(phrase("reject_busy"))
    data = _load()
    kept = [item for item in data.get("files") or [] if item.get("id") != file_id]
    if len(kept) == len(data.get("files") or []):
        raise KeyError("没有这个文件")
    _file_path(file_id).unlink(missing_ok=True)
    data["files"] = kept
    _mark_stale(data)
    _save(data)
    return public_check()


def set_step(step_id: str) -> dict[str, Any]:
    if _busy():
        raise ValueError(phrase("reject_busy"))
    if not any(item["id"] == step_id for item in reject_options()["steps"]):
        raise ValueError("没有这一步")
    data = _load()
    data["step"] = step_id
    _save(data)
    return public_check()


def save_items(items: Any) -> dict[str, Any]:
    """保存检查项。用户新增的记成自定义。"""

    if _busy():
        raise ValueError(phrase("reject_busy"))
    data = _load()
    data["items"] = _clean_items(items)
    _save(data)
    return public_check()


def save_checks(checks: Any) -> dict[str, Any]:
    """保存这次启用哪些检查。"""

    if _busy():
        raise ValueError(phrase("reject_busy"))
    enabled = set()
    if isinstance(checks, list):
        for item in checks:
            if isinstance(item, dict) and item.get("enabled"):
                enabled.add(str(item.get("id") or ""))
    data = _load()
    data["checks"] = [
        {"id": item["id"], "enabled": item["id"] in enabled} for item in reject_options()["checks"]
    ]
    _save(data)
    return public_check()


def start_extract() -> dict[str, Any]:
    """从招标文件抽出检查项。"""

    options = reject_options()
    data = _load()
    tenders = _files_of(data, options["tender_role"])
    if len(tenders) < int(options["min_tender_files"]) or not any(item.get("chars") for item in tenders):
        raise ValueError(phrase("reject_need_tender"))
    _begin()
    data["status"] = "running"
    data["message"] = ""
    data["step"] = _step_id("items", data.get("step") or "")
    _save(data)
    threading.Thread(target=_extract, daemon=True).start()
    return public_check()


def start_run() -> dict[str, Any]:
    """按启用的检查种类检查每一份投标文件。"""

    options = reject_options()
    data = _load()
    bids = _files_of(data, options["bid_role"])
    if len(bids) < int(options["min_bid_files"]):
        raise ValueError(phrase("reject_need_bid"))
    chosen = [item for item in data.get("checks") or [] if item.get("enabled")]
    if not chosen:
        raise ValueError("请至少启用一种检查")
    needs_items = {item["id"] for item in options["checks"] if item.get("needs_items")}
    if any(item["id"] in needs_items for item in chosen):
        if not any(item.get("enabled") and str(item.get("text") or "").strip() for item in data.get("items") or []):
            raise ValueError(phrase("reject_need_items"))
    _begin()
    data["status"] = "running"
    data["message"] = ""
    data["findings"] = []
    data["step"] = _step_id("result", data.get("step") or "")
    _save(data)
    threading.Thread(target=_run, daemon=True).start()
    return public_check()


def delete_finding(finding_id: str) -> dict[str, Any]:
    """删掉一条误报。"""

    if _busy():
        raise ValueError(phrase("reject_busy"))
    data = _load()
    kept = [item for item in data.get("findings") or [] if item.get("id") != finding_id]
    if len(kept) == len(data.get("findings") or []):
        raise KeyError("没有这一条")
    data["findings"] = kept
    _save(data)
    return public_check()


def export_csv() -> tuple[str, bytes]:
    data = _load()
    if data.get("status") == "running":
        raise ValueError(phrase("reject_busy"))
    options = reject_options()
    labels = {item["id"]: item["label"] for item in options["checks"]}
    columns = options["export_columns"]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([item["label"] for item in columns])
    for hit in data.get("findings") or []:
        row = {
            "check": labels.get(hit.get("check") or "", hit.get("check") or ""),
            "file": hit.get("file_name") or "",
            "title": hit.get("title") or "",
            "evidence": hit.get("evidence") or "",
            "reason": hit.get("reason") or "",
            "suggestion": hit.get("suggestion") or "",
        }
        writer.writerow([row.get(item["id"], "") for item in columns])
    return options["export_name"], buffer.getvalue().encode("utf-8-sig")


def mark_interrupted() -> None:
    """程序重新打开时，上次没查完的标成中断。"""

    data = _load()
    if data.get("status") != "running":
        return
    data["status"] = "error"
    data["message"] = phrase("interrupted")
    _save(data)


def _begin() -> None:
    global _running
    with _lock:
        if _running:
            raise ValueError(phrase("reject_busy"))
        _running = True


def _busy() -> bool:
    with _lock:
        return _running


def _finish(status: str, message: str, findings: list[dict[str, Any]] | None = None, items: list[dict[str, Any]] | None = None) -> None:
    data = _load()
    data["status"] = status
    data["message"] = message
    if findings is not None:
        data["findings"] = findings
    if items is not None:
        data["items"] = items
    _save(data)


def _end() -> None:
    global _running
    with _lock:
        _running = False


def _mark_stale(data: dict[str, Any]) -> None:
    data["items"] = []
    data["findings"] = []
    data["step"] = _step_id("files", "")
    if data.get("status") in ("done", "error"):
        data["status"] = "idle"
        data["message"] = phrase("reject_changed")


def _step_id(wanted: str, fallback: str) -> str:
    steps = reject_options()["steps"]
    if any(item["id"] == wanted for item in steps):
        return wanted
    return fallback or (steps[0]["id"] if steps else "")


def _files_of(data: dict[str, Any], role_id: str) -> list[dict[str, Any]]:
    return [item for item in data.get("files") or [] if item.get("role") == role_id]


def _extract() -> None:
    try:
        options = reject_options()
        data = _load()
        parts = []
        for item in _files_of(data, options["tender_role"]):
            text = extract_text(item["name"], _file_path(item["id"]).read_bytes())
            if text.strip():
                parts.append(f"【{item['name']}】\n{text}")
        prompt = fill_prompt(_read_prompt(options["extract_prompt"]), tender=store.clip_text("\n\n".join(parts)))
        raw = _load_json_text(complete(prompt))
        found = _clean_items(raw.get("items") if isinstance(raw, dict) else [])
        for item in found:
            item["source"] = "extract"
        custom = [item for item in data.get("items") or [] if item.get("source") == "custom"]
        if not found and not custom:
            raise ValueError("没有抽出检查项")
        _finish("done", "", items=found + custom)
    except Exception as exc:
        _finish("error", str(exc))
    finally:
        _end()


def _run() -> None:
    try:
        options = reject_options()
        data = _load()
        enabled = {item["id"] for item in data.get("checks") or [] if item.get("enabled")}
        checks = [item for item in options["checks"] if item["id"] in enabled]
        items = [item for item in data.get("items") or [] if item.get("enabled") and str(item.get("text") or "").strip()]
        extracted = "\n".join(f"- {item['text']}" for item in items if item.get("source") != "custom")
        custom = "\n".join(f"- {item['text']}" for item in items if item.get("source") == "custom")
        findings: list[dict[str, Any]] = []
        for bid in _files_of(data, options["bid_role"]):
            text = store.clip_text(extract_text(bid["name"], _file_path(bid["id"]).read_bytes()))
            for check in checks:
                prompt = fill_prompt(
                    _read_prompt(check["prompt"]),
                    items=extracted or "无",
                    custom=custom or "无",
                    file_name=str(bid.get("name") or ""),
                    bid=text,
                )
                raw = _load_json_text(complete(prompt))
                findings.extend(_clean_findings(raw, check["id"], bid))
        _finish("done", "", findings=findings)
    except Exception as exc:
        _finish("error", str(exc))
    finally:
        _end()


def _clean_items(raw: Any) -> list[dict[str, Any]]:
    found = []
    rows = raw if isinstance(raw, list) else []
    for item in rows:
        if isinstance(item, str):
            text = item.strip()
            source = "custom"
            enabled = True
            item_id = uuid.uuid4().hex[:8]
        elif isinstance(item, dict):
            text = str(item.get("text") or "").strip()
            source = "custom" if item.get("source") == "custom" else "extract"
            enabled = bool(item.get("enabled", True))
            item_id = str(item.get("id") or uuid.uuid4().hex[:8])
        else:
            continue
        if not text:
            continue
        found.append({"id": item_id, "text": text, "source": source, "enabled": enabled})
    return found


def _clean_findings(raw: Any, check_id: str, bid: dict[str, Any]) -> list[dict[str, Any]]:
    rows = raw.get("findings") if isinstance(raw, dict) else []
    found = []
    if not isinstance(rows, list):
        return found
    for item in rows:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        found.append(
            {
                "id": uuid.uuid4().hex[:8],
                "check": check_id,
                "file_id": bid.get("id") or "",
                "file_name": bid.get("name") or "",
                "title": title,
                "evidence": str(item.get("evidence") or "").strip(),
                "reason": str(item.get("reason") or "").strip(),
                "suggestion": str(item.get("suggestion") or "").strip(),
            }
        )
    return found


def _read_prompt(relative: str) -> str:
    if not relative:
        raise ValueError("没有这项提示词")
    return (CONFIG_DIR / relative).read_text(encoding="utf-8")


def _load_json_text(raw: str) -> Any:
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
