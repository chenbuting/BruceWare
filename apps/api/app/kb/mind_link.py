"""深度目录的外部口。默认关闭。只有在设置里打开，外面的工具才能拿口令进来。"""

from __future__ import annotations

import secrets
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.local_settings import load_local_settings, save_local_settings

router = APIRouter()


def _stored() -> dict[str, Any]:
    settings = get_settings()
    data = load_local_settings(settings.repo_root)
    door = data.get("mind_door")
    return door if isinstance(door, dict) else {}


def mind_door_public() -> dict[str, Any]:
    """给设置页看的状态。口令也返回，方便复制到别的工具。"""

    settings = get_settings()
    door = _stored()
    return {
        "enabled": bool(door.get("enabled")),
        "token": str(door.get("token") or ""),
        "url": f"http://127.0.0.1:{settings.api_port}{settings.api_prefix}/mcp/mind",
    }


def save_mind_door(enabled: bool, rotate: bool = False) -> dict[str, Any]:
    """打开或关闭外部口。换口令时才新生成一串。"""

    settings = get_settings()
    data = load_local_settings(settings.repo_root)
    door = data.get("mind_door") if isinstance(data.get("mind_door"), dict) else {}
    token = str(door.get("token") or "")
    if rotate or (enabled and not token):
        token = secrets.token_urlsafe(24)
    data["mind_door"] = {"enabled": bool(enabled), "token": token}
    save_local_settings(settings.repo_root, data)
    return mind_door_public()


def _allowed(header: str) -> bool:
    door = _stored()
    if not door.get("enabled"):
        return False
    expected = str(door.get("token") or "")
    got = header.strip()
    if got.lower().startswith("bearer "):
        got = got[7:].strip()
    if not expected or not got:
        return False
    return secrets.compare_digest(got, expected)


@router.post("/mcp/mind")
async def mcp_mind(request: Request):
    """外面的工具主动来调用。没打开或口令不对就拒绝。"""

    if not _allowed(request.headers.get("authorization") or ""):
        return JSONResponse({"ok": False, "error": "外部口没打开，或口令不对"}, status_code=403)
    try:
        message = await request.json()
    except Exception:
        return JSONResponse({"ok": False, "error": "请求不是 JSON"}, status_code=400)
    if not isinstance(message, dict):
        return JSONResponse({"ok": False, "error": "请求不是 JSON"}, status_code=400)
    from mind_mcp import handle_message

    reply = handle_message(message)
    if reply is None:
        return JSONResponse({}, status_code=202)
    return JSONResponse(reply)
