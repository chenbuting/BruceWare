"""外部工具收资料。

一次收一份。正文走现在的导入和清洗，不调用本项目设置里的模型。
图里的字由外面的工具读好后传入，写进现有的识图位置。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterator

from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.session import new_session
from app.kb.assets import list_doc_assets, pack_asset_note, rebuild_search_text
from app.kb.models import KbDocument, KbFolder, KbLibrary
from app.kb.router import _store_uploaded_document
from app.kb.store import safe_filename

# 和网页上识图文字的长度一致。
_IMAGE_TEXT_CAP = 1500
_SKIP_NAMES = {"desktop.ini", "thumbs.db", ".ds_store"}


def ensure_library(db: Session, name: str) -> tuple[KbLibrary, bool]:
    """按名字找到库。没有就新建。返回库，以及这次是不是新建的。"""

    title = (name or "").strip()[:120] or "未命名库"
    row = db.scalar(select(KbLibrary).where(KbLibrary.name == title).order_by(KbLibrary.id.asc()))
    if row is not None:
        return row, False
    row = KbLibrary(name=title, description="")
    db.add(row)
    db.commit()
    db.refresh(row)
    return row, True


def list_library_folders(db: Session, library_id: int) -> list[dict[str, Any]]:
    """列出一个库里的文件夹。"""

    rows = db.scalars(
        select(KbFolder).where(KbFolder.library_id == library_id).order_by(KbFolder.id.asc())
    ).all()
    return [{"id": row.id, "parent_id": row.parent_id, "name": row.name} for row in rows]


def ensure_folder(db: Session, library_id: int, name: str, parent_id: int | None) -> KbFolder:
    """同一层有同名文件夹就用现成的，没有就新建。"""

    title = (name or "").strip()[:200]
    if not title:
        raise ValueError("请填写文件夹名")
    if db.get(KbLibrary, library_id) is None:
        raise ValueError("没有这个库")
    if parent_id is not None and not _folder_in_library(db, library_id, parent_id):
        raise ValueError("上级文件夹不在这个库里")
    row = db.scalar(
        select(KbFolder).where(
            KbFolder.library_id == library_id,
            KbFolder.parent_id == parent_id,
            KbFolder.name == title,
        )
    )
    if row is not None:
        return row
    row = KbFolder(library_id=library_id, parent_id=parent_id, name=title)
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def import_local_file(
    library_id: int,
    path: str,
    folder_id: int | None = None,
    image_text: str = "",
) -> dict[str, Any]:
    """把本机的一份文件收进库。相同文件跳过。图里的字可一并写入。"""

    source = Path(path)
    if not source.is_file():
        return {"ok": False, "error": "找不到这份文件"}
    try:
        data = source.read_bytes()
    except OSError:
        return {"ok": False, "error": "这份文件读不了"}
    file_name = safe_filename(source.name)
    db = new_session()
    try:
        if folder_id is not None and not _folder_in_library(db, library_id, folder_id):
            return {"ok": False, "error": "文件夹不在这个库里"}
        try:
            result = _store_uploaded_document(
                db, library_id, data, file_name, folder_id, "", False, False, "", b""
            )
        except Exception:
            db.rollback()
            return {"ok": False, "error": "这份文件没导入成"}
        if isinstance(result, JSONResponse):
            message = _fail_message(result)
            skipped = "已有相同文件" in message
            return {"ok": False, "skipped": skipped, "error": message}
        doc = result.get("data") or {}
        document_id = int(doc.get("id") or 0)
        attached = False
        if image_text.strip() and document_id:
            attached = _write_image_text(db, document_id, image_text)
            db.commit()
        return {
            "ok": True,
            "document_id": document_id,
            "library_id": library_id,
            "folder_id": doc.get("folder_id"),
            "name": doc.get("file_name") or file_name,
            "chars": int(doc.get("total_chars") or 0),
            "image_text_saved": attached,
        }
    finally:
        db.close()


def set_image_text(document_id: int, image_text: str) -> dict[str, Any]:
    """把外面读到的图里的字写进这份资料。不调用本项目的模型。"""

    db = new_session()
    try:
        row = db.get(KbDocument, document_id)
        if row is None:
            return {"ok": False, "error": "没有这份资料"}
        if not _write_image_text(db, document_id, image_text):
            return {"ok": False, "error": "这份资料里没有图可以写"}
        db.commit()
        fresh = db.get(KbDocument, document_id)
        return {
            "ok": True,
            "document_id": document_id,
            "chars": len((fresh.search_text if fresh else "") or ""),
        }
    finally:
        db.close()


def import_tree(library_name: str, root: str) -> Iterator[dict[str, Any]]:
    """按文件夹原样收进去。做完一份进一份，方便以后接着加。"""

    base = Path(root)
    if not base.is_dir():
        yield {"ok": False, "error": "找不到这个文件夹"}
        return
    db = new_session()
    try:
        library, created = ensure_library(db, library_name)
        library_id = library.id
    finally:
        db.close()
    yield {"ok": True, "library_id": library_id, "library_created": created, "event": "library"}
    files = [item for item in base.rglob("*") if item.is_file() and item.name.lower() not in _SKIP_NAMES]
    files.sort(key=lambda item: str(item).lower())
    for index, item in enumerate(files, start=1):
        folder_id = _ensure_relative_folder(library_id, base, item.parent)
        result = import_local_file(library_id, str(item), folder_id)
        result["index"] = index
        result["total"] = len(files)
        result["event"] = "file"
        yield result


def _ensure_relative_folder(library_id: int, root: Path, folder: Path) -> int | None:
    """把资料目录里的层级建成库里的文件夹。根目录返回空。"""

    try:
        relative = folder.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    parts = [part for part in relative.parts if part and part not in {".", ".."}]
    if not parts:
        return None
    db = new_session()
    try:
        parent_id = None
        current = None
        for part in parts:
            current = ensure_folder(db, library_id, part, parent_id)
            parent_id = current.id
        return current.id if current is not None else None
    finally:
        db.close()


def _folder_in_library(db: Session, library_id: int, folder_id: int | None) -> bool:
    if folder_id is None:
        return True
    row = db.get(KbFolder, folder_id)
    return bool(row and row.library_id == library_id)


def _write_image_text(db: Session, document_id: int, image_text: str) -> bool:
    """写到第一张还没有字的图上。只有一张图时就写这一张。"""

    text = (image_text or "").strip()[:_IMAGE_TEXT_CAP]
    if not text:
        return False
    assets = list_doc_assets(db, document_id)
    if not assets:
        return False
    target = assets[0]
    if len(assets) > 1:
        empty = next((item for item in assets if not (item.ocr_text or "").strip()), None)
        target = empty or assets[0]
    target.ocr_text = pack_asset_note("", "", text)
    row = db.get(KbDocument, document_id)
    if row is not None:
        rebuild_search_text(db, row)
        row.total_chars = len(row.search_text or "")
    return True


def _fail_message(result: JSONResponse) -> str:
    raw = result.body
    if isinstance(raw, memoryview):
        raw = raw.tobytes()
    try:
        payload = json.loads(raw)
    except (TypeError, json.JSONDecodeError):
        return "没导入成"
    return str(payload.get("message") or "没导入成")
