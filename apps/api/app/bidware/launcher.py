"""按模块名片启动或停止独立程序。没有 runtime 的模块不会被这里碰到。"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import yaml

from app.core.config import get_settings


def _read_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"配置格式不对：{path.name}")
    return raw


def _read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    found: dict[str, str] = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        text = line.strip()
        if not text or text.startswith("#") or "=" not in text:
            continue
        key, value = text.split("=", 1)
        found[key.strip()] = value.strip().strip('"').strip("'")
    return found


def _manifest(module_id: str) -> dict[str, Any] | None:
    root = get_settings().modules_dir
    if not root.is_dir():
        return None
    for child in sorted(root.iterdir()):
        path = child / "manifest.yaml"
        if not path.is_file():
            continue
        try:
            raw = _read_yaml(path)
        except Exception:
            continue
        if str(raw.get("id") or child.name).strip() == module_id:
            return raw
    return None


def _program(module_id: str) -> dict[str, Any] | None:
    """读名片里的 runtime，再读该程序自己的配置。没有 runtime 就返回空。"""

    raw = _manifest(module_id)
    if not raw:
        return None
    runtime = raw.get("runtime")
    if not isinstance(runtime, dict):
        return None
    home = (get_settings().repo_root / str(runtime.get("home") or "")).resolve()
    config_path = home / str(runtime.get("config") or "")
    if not config_path.is_file():
        raise ValueError(f"找不到{raw.get('name') or module_id}的配置")
    cfg = _read_yaml(config_path)
    env = _read_env_file(home / str(runtime.get("env_file") or ""))
    bind = str(cfg.get("bind_host") or "")
    public = str(cfg.get("public_host") or bind)
    port = int(cfg.get("port"))
    host_key = str(cfg.get("env_host") or "")
    port_key = str(cfg.get("env_port") or "")
    if host_key and (os.environ.get(host_key) or env.get(host_key)):
        bind = os.environ.get(host_key) or env[host_key]
        public = bind
    if port_key and (os.environ.get(port_key) or env.get(port_key)):
        port = int(os.environ.get(port_key) or env[port_key])
    scheme = str(cfg.get("public_scheme") or "http")
    routes = cfg.get("routes") if isinstance(cfg.get("routes"), dict) else {}
    base = f"{scheme}://{public}:{port}"
    run_dir = home / str(cfg.get("run_dir") or "")
    entry = str(runtime.get("entry") or "")
    return {
        "id": module_id,
        "name": str(raw.get("name") or module_id),
        "home": home,
        "entry": entry,
        "entry_path": home / entry,
        "bind_host": bind,
        "base": base,
        "health_url": base + str(routes.get("health") or ""),
        "model_url": base + str(routes.get("model") or ""),
        "pid_file": run_dir / "pid.json",
        "log_file": run_dir / "server.log",
        "timeout": float(cfg.get("start_timeout_seconds") or 20),
    }


def _pid(program: dict[str, Any]) -> int:
    path: Path = program["pid_file"]
    if not path.is_file():
        return 0
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return 0
    try:
        return int(raw.get("pid") or 0)
    except (TypeError, ValueError):
        return 0


def _alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        completed = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}"],
            capture_output=True,
            text=True,
            check=False,
        )
        text = f"{completed.stdout}\n{completed.stderr}"
        if "No tasks" in text or "没有运行的任务" in text:
            return False
        return str(pid) in text
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


def _command_line(pid: int) -> str:
    if os.name == "nt":
        script = f"(Get-CimInstance Win32_Process -Filter \"ProcessId={int(pid)}\").CommandLine"
        completed = subprocess.run(
            ["powershell", "-NoProfile", "-Command", script],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        return completed.stdout or ""
    cmdline = Path(f"/proc/{pid}/cmdline")
    if not cmdline.is_file():
        return ""
    return cmdline.read_bytes().replace(b"\x00", b" ").decode(errors="ignore")


def _owned(program: dict[str, Any], pid: int) -> bool:
    """确认这个进程确实是该程序，避免误关别人的进程。"""

    if not _alive(pid):
        return False
    line = _command_line(pid).replace("\\", "/").lower()
    home = str(program["home"]).replace("\\", "/").lower()
    entry = str(program["entry"]).lower()
    return bool(entry) and entry in line and home in line


def _healthy(program: dict[str, Any]) -> bool:
    if not program["health_url"]:
        return False
    try:
        response = httpx.get(program["health_url"], timeout=2)
        body = response.json()
    except Exception:
        return False
    return response.status_code == 200 and bool(body.get("ok"))


def _log_tail(program: dict[str, Any]) -> str:
    path: Path = program["log_file"]
    if not path.is_file():
        return ""
    text = path.read_text(encoding="utf-8", errors="ignore").strip()
    lines = [line for line in text.splitlines() if line.strip()]
    return "\n".join(lines[-8:])


def _status(program: dict[str, Any]) -> dict[str, Any]:
    return {
        "running": _healthy(program),
        "url": program["base"] + "/",
        "message": "",
    }


def status_runtime(module_id: str) -> tuple[dict[str, Any] | None, str]:
    try:
        program = _program(module_id)
    except ValueError as exc:
        return None, str(exc)
    if program is None:
        return None, "这个模块没有独立程序"
    return _status(program), ""


def start_runtime(module_id: str) -> tuple[dict[str, Any] | None, str]:
    """打开模块页面时调用。已经在跑就直接返回，不重复启动。"""

    from app.modules.registry import discover_modules

    found = next((item for item in discover_modules() if item.id == module_id), None)
    if found is None:
        return None, "没有这个模块"
    if not found.enabled:
        return None, f"请先在模块里开启{found.name}"
    try:
        program = _program(module_id)
    except ValueError as exc:
        return None, str(exc)
    if program is None:
        return None, "这个模块没有独立程序"
    if _healthy(program):
        return _status(program), ""
    if not program["entry_path"].is_file():
        return None, f"找不到启动文件 {program['entry']}"
    pid = _pid(program)
    if _owned(program, pid):
        return None, "程序已在启动或卡住了。\n" + _log_tail(program)
    program["pid_file"].parent.mkdir(parents=True, exist_ok=True)
    log = open(program["log_file"], "ab")
    kwargs: dict[str, Any] = {}
    if os.name == "nt":
        flags = subprocess.CREATE_NEW_PROCESS_GROUP
        if hasattr(subprocess, "CREATE_NO_WINDOW"):
            flags |= subprocess.CREATE_NO_WINDOW
        kwargs["creationflags"] = flags
    env = os.environ.copy()
    env["PYTHONUNBUFFERED"] = "1"
    try:
        proc = subprocess.Popen(
            [sys.executable, str(program["entry_path"])],
            cwd=str(program["home"]),
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            **kwargs,
        )
    except OSError as exc:
        log.close()
        return None, f"启动失败：{exc}"
    log.close()
    program["pid_file"].write_text(
        json.dumps({"pid": proc.pid, "entry": program["entry"]}, ensure_ascii=False),
        encoding="utf-8",
    )
    deadline = time.time() + program["timeout"]
    while time.time() < deadline:
        if _healthy(program):
            return _status(program), ""
        if proc.poll() is not None:
            break
        time.sleep(0.4)
    tail = _log_tail(program)
    return None, "程序没有在限定时间内启动。\n" + tail if tail else "程序没有在限定时间内启动。"


def stop_runtime(module_id: str) -> str:
    """关闭模块时停掉进程。没有独立程序的模块直接跳过。"""

    try:
        program = _program(module_id)
    except ValueError:
        return ""
    if program is None:
        return ""
    pid = _pid(program)
    if not _owned(program, pid):
        if program["pid_file"].is_file() and not _alive(pid):
            program["pid_file"].unlink(missing_ok=True)
        if _healthy(program):
            return f"{program['name']}在运行，但不是从这里启动的，请先关掉那个窗口"
        return ""
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True, check=False)
    else:
        os.kill(pid, 15)
    deadline = time.time() + 8
    while time.time() < deadline and _alive(pid):
        time.sleep(0.3)
    if _alive(pid):
        return f"没能停掉{program['name']}"
    program["pid_file"].unlink(missing_ok=True)
    return ""


def copy_model(module_id: str) -> tuple[dict[str, Any] | None, str]:
    """把工作台里已保存的对话模型抄给独立程序。密钥只在两个本机程序之间传递。"""

    data, error = status_runtime(module_id)
    if error:
        return None, error
    if not data or not data.get("running"):
        return None, "请先打开这个程序"
    program = _program(module_id)
    if program is None or not program["model_url"]:
        return None, "这个程序没有接收模型配置的地址"
    from app.core.ai import load_llm

    cfg = load_llm()
    if not cfg.get("api_key"):
        return None, "工作台还没填写模型密钥"
    try:
        response = httpx.post(
            program["model_url"],
            json={
                "base_url": cfg.get("base_url") or "",
                "api_key": cfg.get("api_key") or "",
                "model": cfg.get("model") or "",
            },
            timeout=15,
        )
        body = response.json()
    except Exception as exc:
        return None, f"抄模型失败：{exc}"
    if response.status_code >= 400 or not body.get("ok"):
        return None, str(body.get("message") or "抄模型失败")
    return body.get("data") or {}, ""
