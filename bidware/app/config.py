"""读取配置、文案和路径。数值都来自 config 目录，不在业务代码里另写一套。"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG_DIR = ROOT / "config"


def _read_yaml(path: Path) -> dict[str, Any]:
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"配置格式不对：{path.name}")
    return raw


def _read_env_file(path: Path) -> dict[str, str]:
    """读 BidWare 自己的 .env。没有文件就当没覆盖。"""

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


def _as_int(value: Any, label: str) -> int:
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是整数") from exc


def _as_float(value: Any, label: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{label} 必须是数字") from exc


@lru_cache
def app_config() -> dict[str, Any]:
    """合并 app.yaml 和 .env。地址、端口以环境变量为准。"""

    data = _read_yaml(CONFIG_DIR / "app.yaml")
    env = _read_env_file(ROOT / ".env")
    host_key = str(data.get("env_host") or "")
    port_key = str(data.get("env_port") or "")
    if host_key and (os.environ.get(host_key) or env.get(host_key)):
        data["bind_host"] = os.environ.get(host_key) or env.get(host_key)
        data["public_host"] = data["bind_host"]
    if port_key and (os.environ.get(port_key) or env.get(port_key)):
        data["port"] = _as_int(os.environ.get(port_key) or env.get(port_key), "端口")
    data["port"] = _as_int(data.get("port"), "端口")
    return data


def phrases() -> dict[str, str]:
    """固定说法，例如「没有提及」。"""

    raw = _read_yaml(CONFIG_DIR / "phrases.yaml")
    return {str(key): str(value) for key, value in raw.items()}


def phrase(key: str) -> str:
    return phrases().get(key, "")


def fill_prompt(template: str, **slots: str) -> str:
    """把提示词里的 {{名字}} 换成配置或正文。"""

    text = template
    merged = dict(phrases())
    merged.update(slots)
    for key, value in merged.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def root_path(*parts: str) -> Path:
    return ROOT.joinpath(*parts)


def data_path(key: str) -> Path:
    """配置里写的数据文件或目录，相对 BidWare 根目录。"""

    relative = str(app_config().get(key) or "")
    if not relative:
        raise ValueError(f"配置缺少 {key}")
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def public_base() -> str:
    """浏览器打开用的地址。"""

    cfg = app_config()
    scheme = str(cfg.get("public_scheme") or "http")
    host = str(cfg.get("public_host") or cfg.get("bind_host") or "")
    port = cfg["port"]
    return f"{scheme}://{host}:{port}"


def load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return {}
    return raw if isinstance(raw, dict) else {}


def save_json(path: Path, data: dict[str, Any]) -> None:
    """先写临时文件再替换，避免写到一半坏掉。"""

    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def model_settings() -> dict[str, Any]:
    """模型配置。密钥在 data/settings.json，不进项目文件夹。"""

    defaults = app_config().get("model_defaults") or {}
    if not isinstance(defaults, dict):
        defaults = {}
    stored = load_json(data_path("settings_file"))
    model = stored.get("model") if isinstance(stored.get("model"), dict) else {}
    return {
        "base_url": str(model.get("base_url") if "base_url" in model else defaults.get("base_url") or "").strip(),
        "api_key": str(model.get("api_key") or "").strip(),
        "model": str(model.get("model") if "model" in model else defaults.get("model") or "").strip(),
        "timeout_seconds": _as_float(
            model.get("timeout_seconds", defaults.get("timeout_seconds") or 120),
            "超时",
        ),
        "temperature": _as_float(model.get("temperature", defaults.get("temperature") or 0), "温度"),
        "chat_path": str(model.get("chat_path") or defaults.get("chat_path") or "").strip(),
    }


def model_public() -> dict[str, Any]:
    """给页面看的模型配置，不带密钥。"""

    cfg = model_settings()
    return {
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "timeout_seconds": cfg["timeout_seconds"],
        "temperature": cfg["temperature"],
        "has_key": bool(cfg["api_key"]),
    }


def save_model_settings(incoming: dict[str, Any]) -> dict[str, Any]:
    """保存模型。密钥留空表示沿用原来的，避免一改地址就把密钥清掉。"""

    current = model_settings()
    path = data_path("settings_file")
    stored = load_json(path)
    key = str(incoming.get("api_key") or "").strip() or current["api_key"]
    stored["model"] = {
        "base_url": str(incoming.get("base_url") if "base_url" in incoming else current["base_url"]).strip(),
        "api_key": key,
        "model": str(incoming.get("model") if "model" in incoming else current["model"]).strip(),
        "timeout_seconds": _as_float(
            incoming.get("timeout_seconds", current["timeout_seconds"]),
            "超时",
        ),
        "temperature": _as_float(incoming.get("temperature", current["temperature"]), "温度"),
        "chat_path": current["chat_path"],
    }
    save_json(path, stored)
    return model_public()


def image_settings() -> dict[str, Any]:
    """生图配置。尺寸和路径来自 figure.yaml，密钥仍在 settings.json。"""

    defaults = app_config().get("image_defaults") or {}
    if not isinstance(defaults, dict):
        defaults = {}
    figure = _read_yaml(CONFIG_DIR / "figure.yaml")
    image = figure.get("image") if isinstance(figure.get("image"), dict) else {}
    stored = load_json(data_path("settings_file"))
    model = stored.get("image") if isinstance(stored.get("image"), dict) else {}
    return {
        "base_url": str(model.get("base_url") if "base_url" in model else defaults.get("base_url") or "").strip(),
        "api_key": str(model.get("api_key") or "").strip(),
        "model": str(model.get("model") if "model" in model else defaults.get("model") or "").strip(),
        "size": str(image.get("size") or "").strip(),
        "path": str(image.get("path") or "").strip(),
        "timeout_seconds": _as_float(image.get("timeout_seconds") or defaults.get("timeout_seconds") or 180, "生图超时"),
    }


def image_public() -> dict[str, Any]:
    cfg = image_settings()
    return {
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "size": cfg["size"],
        "has_key": bool(cfg["api_key"]),
    }


def save_image_settings(incoming: dict[str, Any]) -> dict[str, Any]:
    """保存生图模型。密钥留空表示沿用原来的。"""

    current = image_settings()
    path = data_path("settings_file")
    stored = load_json(path)
    key = str(incoming.get("api_key") or "").strip() or current["api_key"]
    stored["image"] = {
        "base_url": str(incoming.get("base_url") if "base_url" in incoming else current["base_url"]).strip(),
        "api_key": key,
        "model": str(incoming.get("model") if "model" in incoming else current["model"]).strip(),
    }
    save_json(path, stored)
    return image_public()
