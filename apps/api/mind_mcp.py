"""知识库的外部入口。

外面的工具自己用模型读文件、补图里的字、抽关系和回答。
这里负责收文件和读写深度目录，不调用本项目设置里的模型。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

_API_ROOT = Path(__file__).resolve().parent
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import select

from app.db.session import new_session
from app.kb.intake import ensure_folder, ensure_library, import_local_file, list_library_folders, set_image_text
from app.kb.mind import document_source, graph_context_for_tool, mind_multimodal_enabled, save_tool_graph
from app.kb.models import KbDocument, KbLibrary

_SOURCE_CAP = 12000


def _libraries() -> list[dict[str, Any]]:
    db = new_session()
    try:
        rows = db.scalars(select(KbLibrary).order_by(KbLibrary.id.asc())).all()
        return [{"id": row.id, "name": row.name} for row in rows]
    finally:
        db.close()


def _create_library(name: str) -> dict[str, Any]:
    """按名字准备一个库。已有同名库就用原来的。"""

    db = new_session()
    try:
        row, created = ensure_library(db, name)
        return {"ok": True, "library_id": row.id, "name": row.name, "created": created}
    finally:
        db.close()


def _folders(library_id: int) -> dict[str, Any]:
    db = new_session()
    try:
        if db.get(KbLibrary, library_id) is None:
            return {"ok": False, "error": "没有这个库"}
        return {"ok": True, "library_id": library_id, "folders": list_library_folders(db, library_id)}
    finally:
        db.close()


def _create_folder(library_id: int, name: str, parent_id: int | None) -> dict[str, Any]:
    db = new_session()
    try:
        row = ensure_folder(db, library_id, name, parent_id)
        return {"ok": True, "folder_id": row.id, "parent_id": row.parent_id, "name": row.name}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        db.close()


def _documents(library_id: int) -> dict[str, Any]:
    db = new_session()
    try:
        library = db.get(KbLibrary, library_id)
        if library is None:
            return {"ok": False, "error": "没有这个库"}
        rows = db.scalars(
            select(KbDocument).where(KbDocument.library_id == library_id).order_by(KbDocument.id.asc())
        ).all()
        return {
            "ok": True,
            "library_id": library_id,
            "documents": [{"id": row.id, "name": row.title or row.file_name or ""} for row in rows],
        }
    finally:
        db.close()


def _source(document_id: int) -> dict[str, Any]:
    db = new_session()
    try:
        row = db.get(KbDocument, document_id)
        if row is None:
            return {"ok": False, "error": "没有这份资料"}
        library = db.get(KbLibrary, row.library_id)
        if library is None:
            return {"ok": False, "error": "没有这个库"}
        text = document_source(db, row, mind_multimodal_enabled(library))
        clipped = text[:_SOURCE_CAP]
        return {
            "ok": True,
            "document_id": row.id,
            "library_id": row.library_id,
            "name": row.title or row.file_name or "",
            "truncated": len(text) > len(clipped),
            "text": clipped,
        }
    finally:
        db.close()


def _write(document_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    db = new_session()
    try:
        return save_tool_graph(db, document_id, payload)
    finally:
        db.close()


def _context(library_id: int, question: str) -> dict[str, Any]:
    db = new_session()
    try:
        return graph_context_for_tool(db, library_id, question)
    finally:
        db.close()


TOOLS = [
    {
        "name": "list_libraries",
        "description": "列出本机知识库。",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "create_library",
        "description": "按名字新建一个知识库。同名的库已有就直接用，不重复建。",
        "inputSchema": {
            "type": "object",
            "properties": {"name": {"type": "string"}},
            "required": ["name"],
        },
    },
    {
        "name": "list_folders",
        "description": "列出一个库里的文件夹。",
        "inputSchema": {
            "type": "object",
            "properties": {"library_id": {"type": "integer"}},
            "required": ["library_id"],
        },
    },
    {
        "name": "create_folder",
        "description": "在库里建文件夹。可以套在别的文件夹下面。同一层同名的不重复建。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {"type": "integer"},
                "name": {"type": "string"},
                "parent_id": {"type": "integer"},
            },
            "required": ["library_id", "name"],
        },
    },
    {
        "name": "import_file",
        "description": "把本机的一份文件收进库。一次一份，做完就进库。正文按现有导入清洗。图里的字把你读到的内容放进 image_text，这里不调用本项目的模型。相同文件会跳过。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {"type": "integer"},
                "path": {"type": "string"},
                "folder_id": {"type": "integer"},
                "image_text": {"type": "string"},
            },
            "required": ["library_id", "path"],
        },
    },
    {
        "name": "set_image_text",
        "description": "给已经进库的一份资料补上图里的字。字由当前工具自己读，这里只保存，不调用本项目的模型。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "integer"},
                "image_text": {"type": "string"},
            },
            "required": ["document_id", "image_text"],
        },
    },
    {
        "name": "list_documents",
        "description": "列出一个库里的资料。",
        "inputSchema": {
            "type": "object",
            "properties": {"library_id": {"type": "integer"}},
            "required": ["library_id"],
        },
    },
    {
        "name": "read_document",
        "description": "读取一份资料的正文，供外面的模型自己抽取实体和关系。",
        "inputSchema": {
            "type": "object",
            "properties": {"document_id": {"type": "integer"}},
            "required": ["document_id"],
        },
    },
    {
        "name": "write_graph",
        "description": "把外面模型抽好的实体、事件、关系和别名写入深度目录。每条都要带文件里真实存在的原句。对不上的会丢掉。不调用本项目的模型。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "document_id": {"type": "integer"},
                "entities": {"type": "array"},
                "events": {"type": "array"},
                "relations": {"type": "array"},
                "aliases": {"type": "array"},
            },
            "required": ["document_id"],
        },
    },
    {
        "name": "read_graph_for_question",
        "description": "按问题取出相关的图谱和原句。回答请由当前工具自己的模型来写，两种写法并列，不要判断哪句算数。这里不调用本项目的模型。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "library_id": {"type": "integer"},
                "question": {"type": "string"},
            },
            "required": ["library_id", "question"],
        },
    },
]


def _call_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "list_libraries":
        return {"ok": True, "libraries": _libraries()}
    if name == "create_library":
        return _create_library(str(arguments.get("name") or ""))
    if name == "list_folders":
        return _folders(int(arguments.get("library_id") or 0))
    if name == "create_folder":
        parent = arguments.get("parent_id")
        parent_id = int(parent) if parent else None
        return _create_folder(int(arguments.get("library_id") or 0), str(arguments.get("name") or ""), parent_id)
    if name == "import_file":
        folder = arguments.get("folder_id")
        folder_id = int(folder) if folder else None
        return import_local_file(
            int(arguments.get("library_id") or 0),
            str(arguments.get("path") or ""),
            folder_id,
            str(arguments.get("image_text") or ""),
        )
    if name == "set_image_text":
        return set_image_text(int(arguments.get("document_id") or 0), str(arguments.get("image_text") or ""))
    if name == "list_documents":
        return _documents(int(arguments.get("library_id") or 0))
    if name == "read_document":
        return _source(int(arguments.get("document_id") or 0))
    if name == "write_graph":
        payload = {
            "entities": arguments.get("entities") or [],
            "events": arguments.get("events") or [],
            "relations": arguments.get("relations") or [],
            "aliases": arguments.get("aliases") or [],
        }
        return _write(int(arguments.get("document_id") or 0), payload)
    if name == "read_graph_for_question":
        return _context(int(arguments.get("library_id") or 0), str(arguments.get("question") or ""))
    return {"ok": False, "error": "没有这个工具"}


def _result(text: str, failed: bool = False) -> dict[str, Any]:
    return {"content": [{"type": "text", "text": text}], "isError": failed}


def handle_message(message: dict[str, Any]) -> dict[str, Any] | None:
    """处理一条外部工具的请求。不在这里决定开不开口。"""

    method = str(message.get("method") or "")
    msg_id = message.get("id")
    if method == "notifications/initialized":
        return None
    if method == "initialize":
        version = str((message.get("params") or {}).get("protocolVersion") or "2024-11-05")
        return {
            "jsonrpc": "2.0",
            "id": msg_id,
            "result": {
                "protocolVersion": version,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "bruceware-mind", "version": "0.1.0"},
            },
        }
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": msg_id, "result": {"tools": TOOLS}}
    if method == "tools/call":
        params = message.get("params") or {}
        try:
            data = _call_tool(str(params.get("name") or ""), params.get("arguments") or {})
            failed = data.get("ok") is False
        except Exception as exc:
            data = {"ok": False, "error": str(exc)[:200]}
            failed = True
        return {"jsonrpc": "2.0", "id": msg_id, "result": _result(json.dumps(data, ensure_ascii=False), failed)}
    if msg_id is None:
        return None
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32601, "message": "未知方法"}}


def _read_message() -> dict[str, Any] | None:
    headers: dict[str, str] = {}
    while True:
        line = sys.stdin.buffer.readline()
        if not line:
            return None
        if line in {b"\r\n", b"\n"}:
            break
        text = line.decode("utf-8", errors="replace")
        if ":" not in text:
            continue
        key, value = text.split(":", 1)
        headers[key.strip().lower()] = value.strip()
    length = int(headers.get("content-length") or "0")
    if length <= 0:
        return None
    body = sys.stdin.buffer.read(length)
    data = json.loads(body.decode("utf-8"))
    return data if isinstance(data, dict) else None


def _write_message(payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    sys.stdout.buffer.write(f"Content-Length: {len(raw)}\r\n\r\n".encode("ascii"))
    sys.stdout.buffer.write(raw)
    sys.stdout.buffer.flush()


def main() -> None:
    """一直读外面工具发来的请求。"""

    while True:
        message = _read_message()
        if message is None:
            break
        reply = handle_message(message)
        if reply is not None:
            _write_message(reply)


if __name__ == "__main__":
    main()
