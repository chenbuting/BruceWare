"""文档知识库。资料按文件夹存放，生成的标书不会写回来。"""

from __future__ import annotations

import threading
import uuid
from typing import Any

from app.config import CONFIG_DIR, data_path, load_json, phrase, save_json
from app.extract import ExtractError, extract_text

import yaml

_lock = threading.Lock()


def _config() -> dict[str, Any]:
    raw = yaml.safe_load((CONFIG_DIR / "library.yaml").read_text(encoding="utf-8")) or {}
    return raw if isinstance(raw, dict) else {}


def _root():
    path = data_path("library_dir")
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path():
    return _root() / "index.json"


def _load() -> dict[str, Any]:
    data = load_json(_index_path())
    folders = data.get("folders") if isinstance(data.get("folders"), list) else []
    docs = data.get("docs") if isinstance(data.get("docs"), list) else []
    return {"folders": folders, "docs": docs}


def _save(data: dict[str, Any]) -> None:
    save_json(_index_path(), data)


def known_ids() -> set[str]:
    return {str(item.get("id") or "") for item in _load()["docs"] if item.get("id")}


def public_library() -> dict[str, Any]:
    """给页面看的文件夹和文档，不含大段正文。"""

    cfg = _config()
    data = _load()
    docs = []
    for item in data["docs"]:
        docs.append(
            {
                "id": str(item.get("id") or ""),
                "folder_id": str(item.get("folder_id") or ""),
                "name": str(item.get("name") or ""),
                "chars": int(item.get("chars") or 0),
                "status": str(item.get("status") or ""),
                "error": str(item.get("error") or ""),
            }
        )
    return {
        "note": str(cfg.get("note") or ""),
        "search_note": str(cfg.get("search_note") or ""),
        "folders": data["folders"],
        "docs": docs,
    }


def create_folder(name: str) -> dict[str, Any]:
    title = name.strip()
    if not title:
        raise ValueError("请填写文件夹名称")
    with _lock:
        data = _load()
        data["folders"].append({"id": uuid.uuid4().hex[:8], "name": title})
        _save(data)
    return public_library()


def delete_folder(folder_id: str) -> dict[str, Any]:
    with _lock:
        data = _load()
        if any(str(item.get("folder_id") or "") == folder_id for item in data["docs"]):
            raise ValueError("文件夹里还有文档，先删掉文档")
        folders = [item for item in data["folders"] if str(item.get("id") or "") != folder_id]
        if len(folders) == len(data["folders"]):
            raise KeyError("没有这个文件夹")
        data["folders"] = folders
        _save(data)
    return public_library()


def add_document(folder_id: str, file_name: str, raw: bytes) -> dict[str, Any]:
    """抽出正文并切成小段，方便以后搜索。"""

    title = (file_name or "").strip()
    if not title:
        raise ValueError("请选择文件")
    try:
        text = extract_text(title, raw).strip()
    except ExtractError as exc:
        raise ValueError(str(exc)) from exc
    if not text:
        raise ValueError(phrase("no_text"))
    with _lock:
        data = _load()
        if folder_id and not any(str(item.get("id") or "") == folder_id for item in data["folders"]):
            raise ValueError("请先选择文件夹")
        doc_id = uuid.uuid4().hex[:12]
        folder = _root() / "docs" / doc_id
        folder.mkdir(parents=True, exist_ok=True)
        suffix = "." + title.rsplit(".", 1)[-1].lower() if "." in title else ""
        (folder / f"file{suffix}").write_bytes(raw)
        (folder / "text.txt").write_text(text, encoding="utf-8")
        save_json(folder / "entries.json", {"items": _split(text)})
        data["docs"].append(
            {
                "id": doc_id,
                "folder_id": folder_id,
                "name": title,
                "chars": len(text),
                "status": "done",
                "error": "",
            }
        )
        _save(data)
    return public_library()


def delete_document(doc_id: str) -> dict[str, Any]:
    with _lock:
        data = _load()
        kept = [item for item in data["docs"] if str(item.get("id") or "") != doc_id]
        if len(kept) == len(data["docs"]):
            raise KeyError("没有这份文档")
        data["docs"] = kept
        _save(data)
        folder = _root() / "docs" / doc_id
        if folder.is_dir():
            for path in folder.glob("*"):
                if path.is_file():
                    path.unlink()
            folder.rmdir()
    return public_library()


def read_text(doc_id: str) -> str:
    path = _root() / "docs" / doc_id / "text.txt"
    if not path.is_file():
        raise KeyError("没有这份文档")
    return path.read_text(encoding="utf-8")


def public_text(doc_id: str) -> dict[str, str]:
    data = _load()
    found = next((item for item in data["docs"] if str(item.get("id") or "") == doc_id), None)
    if found is None:
        raise KeyError("没有这份文档")
    return {"id": doc_id, "name": str(found.get("name") or ""), "text": read_text(doc_id)}


def search(keyword: str) -> dict[str, Any]:
    """在已完成文档里按原文查找，不调用模型。"""

    text = keyword.strip()
    cfg = _config()
    limit = int(cfg.get("max_hits") or 0) or 50
    width = int(cfg.get("excerpt_chars") or 0) or 80
    hits = []
    if not text:
        return {"keyword": "", "hits": hits}
    docs = {str(item.get("id") or ""): item for item in _load()["docs"]}
    docs_dir = _root() / "docs"
    if not docs_dir.is_dir():
        return {"keyword": text, "hits": hits}
    for doc_id, item in docs.items():
        if str(item.get("status") or "") != "done":
            continue
        entries = load_json(docs_dir / doc_id / "entries.json").get("items") or []
        for entry in entries:
            body = str(entry.get("text") or "")
            at = body.find(text)
            if at < 0:
                continue
            start = max(0, at - 12)
            hits.append(
                {
                    "doc_id": doc_id,
                    "name": str(item.get("name") or ""),
                    "excerpt": body[start : start + width],
                }
            )
            if len(hits) >= limit:
                return {"keyword": text, "hits": hits}
    return {"keyword": text, "hits": hits}


def bundle(doc_ids: list[Any]) -> str:
    """把选中的文档收成一段，供目录、事实和正文引用。"""

    from app.store import clip_text

    cfg = _config()
    chunks = []
    docs = {str(item.get("id") or ""): item for item in _load()["docs"]}
    for raw_id in doc_ids or []:
        doc_id = str(raw_id or "")
        item = docs.get(doc_id)
        if item is None or str(item.get("status") or "") != "done":
            continue
        try:
            text = read_text(doc_id).strip()
        except KeyError:
            continue
        if not text:
            continue
        chunks.append(f"【{item.get('name') or '资料'}】\n{text}")
    if not chunks:
        return str(cfg.get("empty_text") or "")
    return clip_text("\n\n".join(chunks))


def _split(text: str) -> list[dict[str, str]]:
    size = int(_config().get("entry_chars") or 0) or len(text) or 1
    found = []
    start = 0
    number = 1
    while start < len(text):
        found.append({"id": str(number), "text": text[start : start + size]})
        start += size
        number += 1
    return found
