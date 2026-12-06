"""设置：查看并切换本地 / 远程数据源。"""

import os
import string
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.core.ai import chat_complete, clear_embed_fail, embedding_profile, llm_public
from app.kb.indexing import mark_all_stale
from app.kb.mind_link import mind_door_public, save_mind_door
from app.kb.milvus_store import milvus_public, reset_milvus_client
from app.core.config import describe_database, get_settings, resolve_database_url
from app.core.generated import (
    app_data_dir_for,
    generated_info,
    has_app_data,
    move_app_data,
    sqlite_current_path,
    sqlite_path_for,
    uses_local_sqlite,
)
from app.core.local_settings import (
    build_database_url,
    get_effective_database_url,
    load_local_settings,
    parse_database_form,
    save_local_settings,
)
from app.core.response import fail, ok
from app.db.session import connect_database, dispose_database, get_database_url, new_session, ping_database, try_connect

router = APIRouter()


class DatabaseForm(BaseModel):
    """设置页提交的数据源表单。"""

    mode: Literal["local", "mysql", "postgres"]
    sqlite_path: str = "./data/bruceware.db"
    host: str = ""
    port: int | None = None
    name: str = ""
    user: str = ""
    password: str = Field(default="", description="留空表示不改原密码")


def _settings_payload() -> dict[str, Any]:
    settings = get_settings()
    url = get_database_url() or get_effective_database_url(settings.database_url, settings.repo_root)
    connected, error = ping_database()
    stored = load_local_settings(settings.repo_root)
    db_stored = stored.get("database") or {}
    files_stored = stored.get("files") if isinstance(stored.get("files"), dict) else {}
    files_root = str(files_stored.get("root") or "").strip()
    from app.files.sftp import sftp_public

    db = describe_database(url)
    return {
        "app_name": settings.app_name,
        "api_host": settings.api_host,
        "api_port": settings.api_port,
        "database": {
            **db,
            "connected": connected,
            "error": error,
            "form": parse_database_form(url, db_stored if isinstance(db_stored, dict) else {}),
        },
        "llm": llm_public(),
        "milvus": milvus_public(),
        "mind_door": mind_door_public(),
        "files": {
            "root": files_root,
            "ready": bool(files_root) and Path(files_root).expanduser().is_dir(),
            "sftp": sftp_public(),
            "generated": generated_info(),
        },
    }


@router.get("/settings")
def read_settings():
    """当前配置，密码不返回。"""

    return ok(_settings_payload())


def _prepare_url(form: DatabaseForm) -> tuple[str, str] | Any:
    from app.core.config import resolve_database_url

    settings = get_settings()
    stored = load_local_settings(settings.repo_root).get("database") or {}
    old_password = str(stored.get("password") or "") if isinstance(stored, dict) else ""
    try:
        url = build_database_url(form.model_dump(), old_password)
    except ValueError as exc:
        return fail(str(exc))
    return url, resolve_database_url(url, settings.repo_root)


@router.post("/settings/test-database")
def test_database(form: DatabaseForm):
    """只测试，不切换。"""

    prepared = _prepare_url(form)
    if not isinstance(prepared, tuple):
        return prepared
    _, resolved = prepared
    ok_conn, error = try_connect(resolved)
    if not ok_conn:
        return fail(f"连不上：{error}")
    return ok({"connected": True})


@router.put("/settings/database")
def save_database(form: DatabaseForm):
    """测试通过后写入本机设置并切换。"""

    prepared = _prepare_url(form)
    if not isinstance(prepared, tuple):
        return prepared
    raw_url, resolved = prepared
    ok_conn, error = try_connect(resolved)
    if not ok_conn:
        return fail(f"连不上，未保存：{error}")

    settings = get_settings()
    existing = load_local_settings(settings.repo_root)
    stored = existing.get("database") if isinstance(existing.get("database"), dict) else {}
    password = form.password or str(stored.get("password") or "")
    existing["database"] = {
        "mode": form.mode,
        "url": raw_url,
        "sqlite_path": form.sqlite_path,
        "host": form.host,
        "port": form.port,
        "name": form.name,
        "user": form.user,
        "password": password,
    }
    save_local_settings(settings.repo_root, existing)
    connect_database(resolved)
    return ok(_settings_payload())


class LlmForm(BaseModel):
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    image_base_url: str = ""
    image_model: str = "gpt-image-1"
    embedding_base_url: str = ""
    embedding_model: str = "text-embedding-3-small"
    api_key: str = Field(default="", description="留空表示不改原 Key")
    image_api_key: str = Field(default="", description="留空表示不改原生图 Key")
    embedding_api_key: str = Field(default="", description="留空表示不改原向量 Key")
    milvus_uri: str | None = None
    milvus_token: str = Field(default="", description="留空表示不改原 Milvus 口令")
    milvus_collection: str | None = None


class MindDoorForm(BaseModel):
    enabled: bool = False
    rotate: bool = False


@router.put("/settings/mind-door")
def update_mind_door(form: MindDoorForm):
    """打开或关闭深度目录的外部口。不主动去连任何工具。"""

    save_mind_door(form.enabled, form.rotate)
    return ok(_settings_payload())


@router.put("/settings/llm")
def save_llm(form: LlmForm):
    """保存 AI 接口，Key 留空则沿用原来的。"""

    settings = get_settings()
    existing = load_local_settings(settings.repo_root)
    old_profile = embedding_profile()
    old = existing.get("llm") if isinstance(existing.get("llm"), dict) else {}
    key = form.api_key.strip() or str(old.get("api_key") or "")
    image_key = form.image_api_key.strip() or str(old.get("image_api_key") or "")
    embedding_key = form.embedding_api_key.strip() or str(old.get("embedding_api_key") or "")
    existing["llm"] = {
        "base_url": form.base_url.strip() or "https://api.openai.com/v1",
        "model": form.model.strip() or "gpt-4o-mini",
        "image_base_url": form.image_base_url.strip(),
        "image_model": form.image_model.strip() or "gpt-image-1",
        "api_key": key,
        "image_api_key": image_key,
        "embedding_base_url": form.embedding_base_url.strip(),
        "embedding_api_key": embedding_key,
        "embedding_model": form.embedding_model.strip() or "text-embedding-3-small",
    }
    if form.milvus_uri is not None:
        old_milvus = existing.get("milvus") if isinstance(existing.get("milvus"), dict) else {}
        token = form.milvus_token.strip() or str(old_milvus.get("token") or "")
        collection = (form.milvus_collection or "").strip() or "kb_chunks"
        existing["milvus"] = {
            "uri": form.milvus_uri.strip(),
            "token": token,
            "collection": collection,
        }
        reset_milvus_client()
    save_local_settings(settings.repo_root, existing)
    clear_embed_fail()
    if embedding_profile() != old_profile:
        # 换了向量模型或地址：旧向量不能再用，标成待重算，不在提问时偷偷重算。
        db = new_session()
        try:
            mark_all_stale(db)
        except Exception:
            db.rollback()
        finally:
            db.close()
    return ok(_settings_payload())


@router.post("/settings/test-llm")
def test_llm():
    """发一句测试，看 AI 能不能用。"""

    try:
        text = chat_complete(
            [{"role": "user", "content": "只回复两个字：成功"}],
            timeout=30,
        )
    except ValueError as exc:
        return fail(str(exc))
    return ok({"reply": text})


class FilesForm(BaseModel):
    root: str = ""
    move_generated: bool = False


class SftpForm(BaseModel):
    host: str = ""
    port: int = 22
    user: str = ""
    password: str = Field(default="", description="留空表示不改原密码")
    remote: str = ""


def _windows_drives() -> list[Path]:
    if hasattr(os, "listdrives"):
        return [Path(item) for item in os.listdrives()]
    found: list[Path] = []
    for letter in string.ascii_uppercase:
        path = Path(f"{letter}:/")
        if path.exists():
            found.append(path)
    return found


def _folder_name(path: Path) -> str:
    text = path.name
    if text:
        return text
    drive = path.drive
    return f"{drive}\\" if drive else str(path)


@router.get("/settings/files/browse")
def browse_folders(path: str = ""):
    """列出本机文件夹，给设置页点选根目录。"""

    raw = path.strip()
    if not raw:
        drives = _windows_drives() if os.name == "nt" else [Path("/")]
        return ok(
            {
                "path": "",
                "parent": "",
                "crumbs": [{"name": "此电脑" if os.name == "nt" else "根目录", "path": ""}],
                "folders": [{"name": _folder_name(item), "path": str(item)} for item in drives],
            }
        )
    current = Path(raw).expanduser()
    if not current.exists() or not current.is_dir():
        return fail("这个文件夹打不开")
    current = current.resolve()
    crumbs = [{"name": "此电脑" if os.name == "nt" else "根目录", "path": ""}]
    if current.drive:
        crumbs.append({"name": f"{current.drive}\\", "path": str(Path(current.anchor))})
    walked = Path(current.anchor) if current.anchor else Path("/")
    for part in current.parts[1:]:
        walked = walked / part
        crumbs.append({"name": part, "path": str(walked)})
    parent = ""
    if current.parent != current:
        parent = str(current.parent)
        if current.drive and current == Path(current.anchor):
            parent = ""
    folders: list[dict[str, str]] = []
    try:
        children = sorted(current.iterdir(), key=lambda item: item.name.lower())
    except OSError:
        return fail("没有权限看这个文件夹")
    for child in children:
        try:
            if child.is_dir():
                folders.append({"name": child.name, "path": str(child)})
        except OSError:
            continue
    return ok({"path": str(current), "parent": parent, "crumbs": crumbs, "folders": folders})


def _point_sqlite_to_pack(existing: dict, files_root: str) -> str | None:
    """本地库改到根目录下的 BruceWare；远程库不动。"""

    if not uses_local_sqlite(existing):
        return None
    sqlite = sqlite_path_for(files_root, True)
    sqlite.parent.mkdir(parents=True, exist_ok=True)
    raw = f"sqlite:///{sqlite.resolve().as_posix()}"
    db = existing.get("database") if isinstance(existing.get("database"), dict) else {}
    existing["database"] = {
        **db,
        "mode": "local",
        "url": raw,
        "sqlite_path": str(sqlite),
    }
    return resolve_database_url(raw, get_settings().repo_root)


@router.put("/settings/files")
def save_files(form: FilesForm):
    """保存文件柜根目录，文件夹必须已经存在。"""

    raw = form.root.strip()
    if not raw:
        return fail("请填写根目录")
    path = Path(raw).expanduser()
    if not path.exists():
        return fail("这个文件夹不存在")
    if not path.is_dir():
        return fail("必须是文件夹")
    settings = get_settings()
    existing = load_local_settings(settings.repo_root)
    files = existing.get("files") if isinstance(existing.get("files"), dict) else {}
    old_root = str(files.get("root") or "").strip()
    local_sqlite = uses_local_sqlite(existing)
    follow = bool(files.get("generated_follow"))
    old_pack = app_data_dir_for(old_root, follow)
    new_pack = app_data_dir_for(str(path), True)
    same_pack = False
    try:
        same_pack = old_pack.resolve() == new_pack.resolve()
    except OSError:
        pass
    if not form.move_generated and not same_pack and has_app_data(old_root, follow):
        return fail("已有项目文件或数据库。换根目录要选一起搬；不搬会找不到原件。")
    old_url = get_database_url() or get_effective_database_url(settings.database_url, settings.repo_root)
    moved_db: list[Path] = []
    if form.move_generated:
        if local_sqlite:
            dispose_database()
        try:
            moved_db = move_app_data(old_root, str(path), move_db=local_sqlite)
        except ValueError as exc:
            if local_sqlite:
                connect_database(old_url)
            return fail(str(exc))
        except OSError as exc:
            if local_sqlite:
                connect_database(old_url)
            return fail(f"搬家失败：{exc}")
    files["root"] = str(path)
    files["generated_follow"] = True
    existing["files"] = files
    current_db = sqlite_current_path(existing)
    db_has_data = current_db.is_file() and current_db.stat().st_size > 0
    # 没搬文件、旧库又有数据时，不要把库指到新位置，否则会连到一个空库。
    next_url = _point_sqlite_to_pack(existing, str(path)) if (form.move_generated or not db_has_data) else None
    try:
        save_local_settings(settings.repo_root, existing)
    except Exception as exc:
        if local_sqlite:
            connect_database(old_url)
        return fail(f"设置没保存，旧库还留着：{exc}")
    if next_url:
        try:
            connect_database(next_url)
        except Exception as exc:
            return fail(f"根目录已保存，但新位置的数据库连不上：{exc}。旧库还留着。")
    # 设置和新库都确认可用后，才删旧的源库；删不掉就留着，不影响使用。
    for item in moved_db:
        _remove_sqlite_files(item)
    return ok(_settings_payload())


def _remove_sqlite_files(path: Path) -> None:
    """删掉搬走的源库和它的 WAL/SHM，删不掉就算了。"""

    for item in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            if item.is_file():
                item.unlink()
        except OSError:
            continue


def _sftp_payload(form: SftpForm) -> dict:
    settings = get_settings()
    existing = load_local_settings(settings.repo_root)
    files = existing.get("files") if isinstance(existing.get("files"), dict) else {}
    old = files.get("sftp") if isinstance(files.get("sftp"), dict) else {}
    password = form.password or str(old.get("password") or "")
    return {
        "host": form.host.strip(),
        "port": form.port or 22,
        "user": form.user.strip(),
        "password": password,
        "remote": (form.remote or "").strip() or "/",
    }


@router.post("/settings/files/sftp/test")
def test_files_sftp(form: SftpForm):
    from app.files.sftp import test_connection

    cfg = _sftp_payload(form)
    if not (cfg["host"] and cfg["user"] and cfg["password"]):
        return fail("请填写地址、账号和密码")
    try:
        test_connection(cfg)
    except ValueError as exc:
        return fail(str(exc))
    return ok(True)


@router.put("/settings/files/sftp")
def save_files_sftp(form: SftpForm):
    """保存服务器文件夹，先试连再写入。"""

    from app.files.sftp import reset_connection, test_connection

    cfg = _sftp_payload(form)
    if not (cfg["host"] and cfg["user"] and cfg["password"] and cfg["remote"]):
        return fail("请填写地址、账号、密码和远程文件夹")
    try:
        test_connection(cfg)
    except ValueError as exc:
        return fail(str(exc))
    settings = get_settings()
    existing = load_local_settings(settings.repo_root)
    files = existing.get("files") if isinstance(existing.get("files"), dict) else {}
    files["sftp"] = cfg
    existing["files"] = files
    save_local_settings(settings.repo_root, existing)
    reset_connection()
    return ok(_settings_payload())
