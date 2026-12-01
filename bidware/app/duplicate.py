"""标书查重。比多份投标文件的属性、标题、正文和图片。规则在 config/duplicate.yaml。"""

from __future__ import annotations

import csv
import hashlib
import io
import threading
import uuid
import zipfile
from io import BytesIO
from typing import Any

from app.catalog import duplicate_options
from app.config import data_path, load_json, phrase, save_json
from app.extract import extract_text

_lock = threading.Lock()
_running = False


def _dir():
    path = data_path("duplicate_dir")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _check_path():
    return _dir() / "check.json"


def _file_path(file_id: str):
    return _dir() / "files" / file_id


def _load() -> dict[str, Any]:
    data = load_json(_check_path())
    data.setdefault("status", "idle")
    data.setdefault("message", "")
    data.setdefault("files", [])
    data.setdefault("hits", [])
    return data


def _save(data: dict[str, Any]) -> None:
    save_json(_check_path(), data)


def _role(role_id: str) -> dict[str, str] | None:
    for item in duplicate_options()["roles"]:
        if item["id"] == role_id:
            return item
    return None


def public_check() -> dict[str, Any]:
    """给页面的查重状态。不带文件正文。"""

    options = duplicate_options()
    data = _load()
    files = []
    for item in data.get("files") or []:
        files.append(
            {
                "id": item.get("id") or "",
                "name": item.get("name") or "",
                "role": item.get("role") or "",
                "chars": item.get("chars") or 0,
            }
        )
    return {
        "status": data.get("status") or "idle",
        "message": data.get("message") or "",
        "files": files,
        "hits": data.get("hits") or [],
        "roles": options["roles"],
        "dimensions": options["dimensions"],
        "min_bid_files": options["min_bid_files"],
    }


def add_file(role_id: str, file_name: str, raw: bytes, text: str) -> dict[str, Any]:
    """放进一次查重。换了文件就清掉上次结果。"""

    if _busy():
        raise ValueError(phrase("duplicate_busy"))
    if _role(role_id) is None:
        raise ValueError("没有这种文件")
    data = _load()
    file_id = uuid.uuid4().hex[:12]
    folder = _dir() / "files"
    folder.mkdir(parents=True, exist_ok=True)
    _file_path(file_id).write_bytes(raw)
    data["files"].append(
        {
            "id": file_id,
            "name": file_name,
            "role": role_id,
            "chars": len(text),
        }
    )
    _mark_stale(data)
    _save(data)
    return public_check()


def remove_file(file_id: str) -> dict[str, Any]:
    if _busy():
        raise ValueError(phrase("duplicate_busy"))
    data = _load()
    kept = [item for item in data.get("files") or [] if item.get("id") != file_id]
    if len(kept) == len(data.get("files") or []):
        raise KeyError("没有这个文件")
    _file_path(file_id).unlink(missing_ok=True)
    data["files"] = kept
    _mark_stale(data)
    _save(data)
    return public_check()


def start_check() -> dict[str, Any]:
    """开始比较。投标文件不够就拒绝。"""

    global _running
    options = duplicate_options()
    data = _load()
    bids = [item for item in data.get("files") or [] if item.get("role") == options["compare_role"]]
    if len(bids) < int(options["min_bid_files"]):
        raise ValueError(phrase("duplicate_need_files"))
    with _lock:
        if _running:
            raise ValueError(phrase("duplicate_busy"))
        _running = True
    data["status"] = "running"
    data["message"] = ""
    data["hits"] = []
    _save(data)
    threading.Thread(target=_run, daemon=True).start()
    return public_check()


def export_csv() -> tuple[str, bytes]:
    """把已有结果写成表格。任务还在跑时不导出。"""

    data = _load()
    if data.get("status") == "running":
        raise ValueError(phrase("duplicate_busy"))
    options = duplicate_options()
    labels = {item["id"]: item["label"] for item in options["dimensions"]}
    columns = options["export_columns"]
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([item["label"] for item in columns])
    for hit in data.get("hits") or []:
        row = {
            "dimension": labels.get(hit.get("dimension") or "", hit.get("dimension") or ""),
            "text": hit.get("text") or "",
            "files": "、".join(hit.get("files") or []),
        }
        writer.writerow([row.get(item["id"], "") for item in columns])
    return options["export_name"], buffer.getvalue().encode("utf-8-sig")


def mark_interrupted() -> None:
    """程序重新打开时，上次没比完的查重标成中断。"""

    data = _load()
    if data.get("status") != "running":
        return
    data["status"] = "error"
    data["message"] = phrase("interrupted")
    _save(data)


def _busy() -> bool:
    with _lock:
        return _running


def _mark_stale(data: dict[str, Any]) -> None:
    data["hits"] = []
    if data.get("status") in ("done", "error"):
        data["status"] = "idle"
        data["message"] = phrase("duplicate_changed")


def _run() -> None:
    global _running
    try:
        data = _load()
        prepared = [_prepare(item) for item in data.get("files") or []]
        data["hits"] = _compare(prepared)
        data["status"] = "done"
        data["message"] = ""
        _save(data)
    except Exception as exc:
        data = _load()
        data["status"] = "error"
        data["message"] = str(exc)
        _save(data)
    finally:
        with _lock:
            _running = False


def _prepare(item: dict[str, Any]) -> dict[str, Any]:
    raw = _file_path(str(item.get("id") or "")).read_bytes()
    name = str(item.get("name") or "")
    text = extract_text(name, raw)
    return {
        "name": name,
        "role": item.get("role") or "",
        "meta": _meta(name, raw),
        "headings": _headings(name, raw),
        "paragraphs": _paragraphs(text),
        "images": _images(name, raw),
    }


def _paragraphs(text: str) -> list[str]:
    options = duplicate_options()
    least = int(options["min_chars"])
    found = []
    for line in text.splitlines():
        cleaned = " ".join(line.split())
        if len(cleaned) >= least:
            found.append(cleaned)
    return found


def _meta(file_name: str, raw: bytes) -> dict[str, str]:
    suffix = _suffix(file_name)
    from app.config import app_config

    cfg = app_config()
    if suffix in set(cfg.get("docx_suffixes") or []):
        return _docx_meta(raw)
    if suffix in set(cfg.get("pdf_suffixes") or []):
        return _pdf_meta(raw)
    return {}


def _docx_meta(raw: bytes) -> dict[str, str]:
    from docx import Document

    props = Document(BytesIO(raw)).core_properties
    found = {}
    for field in duplicate_options()["meta_fields"]:
        key = str(field.get("docx") or "")
        if not key:
            continue
        found[field["id"]] = str(getattr(props, key, "") or "").strip()
    return found


def _pdf_meta(raw: bytes) -> dict[str, str]:
    from pypdf import PdfReader

    info = PdfReader(BytesIO(raw)).metadata
    found = {}
    for field in duplicate_options()["meta_fields"]:
        key = str(field.get("pdf") or "")
        value = ""
        if info is not None and key:
            value = str(info.get(key) or "")
        found[field["id"]] = value.strip()
    return found


def _headings(file_name: str, raw: bytes) -> list[str]:
    from app.config import app_config

    suffix = _suffix(file_name)
    if suffix not in set(app_config().get("docx_suffixes") or []):
        return []
    from docx import Document

    prefixes = tuple(duplicate_options()["heading_prefixes"])
    found = []
    for paragraph in Document(BytesIO(raw)).paragraphs:
        style = paragraph.style.name if paragraph.style is not None else ""
        title = " ".join((paragraph.text or "").split())
        if title and style.startswith(prefixes):
            found.append(title)
    return found


def _images(file_name: str, raw: bytes) -> list[str]:
    from app.config import app_config

    suffix = _suffix(file_name)
    cfg = app_config()
    if suffix in set(cfg.get("docx_suffixes") or []):
        return _docx_images(raw)
    if suffix in set(cfg.get("pdf_suffixes") or []):
        return _pdf_images(raw, int(cfg.get("max_pdf_pages") or 0))
    return []


def _docx_images(raw: bytes) -> list[str]:
    found = []
    with zipfile.ZipFile(BytesIO(raw)) as package:
        for info in package.infolist():
            if not info.filename.startswith("word/media/") or info.is_dir():
                continue
            found.append(hashlib.sha256(package.read(info)).hexdigest())
    return found


def _pdf_images(raw: bytes, max_pages: int) -> list[str]:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(raw))
    pages = reader.pages[:max_pages] if max_pages > 0 else reader.pages
    found = []
    for page in pages:
        try:
            images = list(page.images)
        except Exception:
            continue
        for image in images:
            blob = getattr(image, "data", b"") or b""
            if blob:
                found.append(hashlib.sha256(blob).hexdigest())
    return found


def _compare(files: list[dict[str, Any]]) -> list[dict[str, Any]]:
    options = duplicate_options()
    limit = int(options["max_hits"])
    bids = [item for item in files if item["role"] == options["compare_role"]]
    tenders = [item for item in files if item["role"] == options["source_role"]]
    hits: list[dict[str, Any]] = []
    hits.extend(_shared_meta(bids, options))
    hits.extend(_shared_text(bids, tenders, "outline", "headings"))
    hits.extend(_shared_text(bids, tenders, "body", "paragraphs"))
    hits.extend(_shared_images(bids, tenders))
    if limit > 0:
        trimmed: list[dict[str, Any]] = []
        counts: dict[str, int] = {}
        for hit in hits:
            kind = str(hit.get("dimension") or "")
            counts[kind] = counts.get(kind, 0) + 1
            if counts[kind] <= limit:
                trimmed.append(hit)
        return trimmed
    return hits


def _ignored(value: str) -> bool:
    folded = value.casefold()
    for item in duplicate_options()["ignore_values"]:
        if folded == item.casefold():
            return True
    return False


def _shared_meta(bids: list[dict[str, Any]], options: dict[str, Any]) -> list[dict[str, Any]]:
    hits = []
    for field in options["meta_fields"]:
        grouped: dict[str, list[str]] = {}
        for item in bids:
            value = str(item["meta"].get(field["id"]) or "").strip()
            if not value or _ignored(value):
                continue
            grouped.setdefault(value, []).append(item["name"])
        for value, names in grouped.items():
            unique = _unique(names)
            if len(unique) < 2:
                continue
            hits.append(_hit("meta", f"{field['label']}：{value}", unique))
    return hits


def _shared_text(
    bids: list[dict[str, Any]],
    tenders: list[dict[str, Any]],
    dimension: str,
    key: str,
) -> list[dict[str, Any]]:
    quoted = set()
    for item in tenders:
        quoted.update(item[key])
    grouped: dict[str, list[str]] = {}
    for item in bids:
        for text in dict.fromkeys(item[key]):
            if text in quoted:
                continue
            grouped.setdefault(text, []).append(item["name"])
    hits = []
    for text, names in grouped.items():
        unique = _unique(names)
        if len(unique) < 2:
            continue
        hits.append(_hit(dimension, text, unique))
    return hits


def _shared_images(bids: list[dict[str, Any]], tenders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    quoted = {image for item in tenders for image in item["images"]}
    grouped: dict[str, list[str]] = {}
    for item in bids:
        for digest in dict.fromkeys(item["images"]):
            if digest in quoted:
                continue
            grouped.setdefault(digest, []).append(item["name"])
    hits = []
    for digest, names in grouped.items():
        unique = _unique(names)
        if len(unique) < 2:
            continue
        hits.append(_hit("image", f"相同图片 {digest[:12]}", unique))
    return hits


def _hit(dimension: str, text: str, files: list[str]) -> dict[str, Any]:
    return {"dimension": dimension, "text": text, "files": files}


def _unique(names: list[str]) -> list[str]:
    return list(dict.fromkeys(names))


def _suffix(file_name: str) -> str:
    dot = file_name.rfind(".")
    if dot < 0:
        return ""
    return file_name[dot:].lower()
