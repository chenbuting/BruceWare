"""调用兼容 OpenAI 的对话接口。"""

import json
import ssl
import time
from collections.abc import Iterator
from io import BytesIO
from typing import Any

import httpx
from PIL import Image

from app.core.config import get_settings
from app.core.local_settings import load_local_settings


def _ssl_context() -> ssl.SSLContext:
    """兼容一些中转站不规范的 HTTPS。"""
    ctx = ssl.create_default_context()
    if hasattr(ssl, "OP_IGNORE_UNEXPECTED_EOF"):
        ctx.options |= ssl.OP_IGNORE_UNEXPECTED_EOF
    if hasattr(ssl, "OP_LEGACY_SERVER_CONNECT"):
        ctx.options |= ssl.OP_LEGACY_SERVER_CONNECT
    try:
        ctx.set_ciphers("DEFAULT@SECLEVEL=1")
    except ssl.SSLError:
        pass
    return ctx


def _is_ssl_break(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(word in text for word in ("ssl", "eof", "unexpected_eof", "certificate", "wrong version number"))


def _post(
    url: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
    json: Any = None,
    data: Any = None,
    files: Any = None,
    timeout_message: str | None = None,
) -> httpx.Response:
    last: Exception | None = None
    for verify in (_ssl_context(), False):
        for attempt in range(3):
            try:
                with httpx.Client(timeout=httpx.Timeout(timeout, connect=20), verify=verify, follow_redirects=True) as client:
                    return client.post(url, headers=headers, json=json, data=data, files=files)
            except Exception as exc:
                last = exc
                text = str(exc).lower()
                if "timeout" in text or "timed out" in text:
                    raise ValueError(timeout_message or "AI 请求超时。照片太大或接口太慢，请换一张小一点的图再试。") from exc
                if not _is_ssl_break(exc) and attempt == 0:
                    break
                time.sleep(0.8 * (attempt + 1))
    raise ValueError(f"AI 请求失败：{last}") from last


def _shrink_image(data: bytes, max_side: int = 768) -> bytes:
    """压成较小 JPEG，生图少超时。"""
    try:
        image = Image.open(BytesIO(data)).convert("RGB")
        image.thumbnail((max_side, max_side))
        buf = BytesIO()
        image.save(buf, format="JPEG", quality=78)
        return buf.getvalue()
    except Exception:
        return data


def load_llm() -> dict[str, str]:
    stored = load_local_settings(get_settings().repo_root).get("llm") or {}
    if not isinstance(stored, dict):
        stored = {}
    return {
        "base_url": str(stored.get("base_url") or "https://api.openai.com/v1").strip(),
        "api_key": str(stored.get("api_key") or "").strip(),
        "model": str(stored.get("model") or "gpt-4o-mini").strip(),
        "image_base_url": str(stored.get("image_base_url") or "").strip(),
        "image_api_key": str(stored.get("image_api_key") or "").strip(),
        "image_model": str(stored.get("image_model") or "gpt-image-1").strip() or "gpt-image-1",
        "embedding_base_url": str(stored.get("embedding_base_url") or "").strip(),
        "embedding_api_key": str(stored.get("embedding_api_key") or "").strip(),
        "embedding_model": str(stored.get("embedding_model") or "text-embedding-3-small").strip()
        or "text-embedding-3-small",
    }


def llm_public() -> dict[str, Any]:
    cfg = load_llm()
    return {
        "base_url": cfg["base_url"],
        "model": cfg["model"],
        "image_base_url": cfg.get("image_base_url") or "",
        "image_model": cfg.get("image_model") or "gpt-image-1",
        "embedding_base_url": cfg.get("embedding_base_url") or "",
        "embedding_model": cfg.get("embedding_model") or "text-embedding-3-small",
        "has_key": bool(cfg["api_key"]),
        "has_image_key": bool(cfg.get("image_api_key")),
        "has_embedding_key": bool(cfg.get("embedding_api_key")),
    }


def _image_auth() -> tuple[str, str, str]:
    """生图用自己的地址和 Key；没填就退回对话那套。"""
    cfg = load_llm()
    key = cfg.get("image_api_key") or cfg["api_key"]
    if not key:
        raise ValueError("请先在设置里填写生图 Key，或填写对话 Key")
    return cfg.get("image_base_url") or cfg["base_url"], key, cfg.get("image_model") or "gpt-image-1"


def _embeddings_url(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/embeddings"):
        return url
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if url.endswith("/v1"):
        return f"{url}/embeddings"
    return f"{url}/v1/embeddings"


def embedding_profile() -> str:
    """当前向量模型；单独填了向量地址也会记上，对得上才不用重算。"""

    cfg = load_llm()
    model = cfg.get("embedding_model") or "text-embedding-3-small"
    extra = (cfg.get("embedding_base_url") or "").rstrip("/")
    return f"{model}@{extra}" if extra else model


def _embedding_auth() -> tuple[str, str, str]:
    """向量用自己的地址和 Key；没填就退回对话那套。"""

    cfg = load_llm()
    key = cfg.get("embedding_api_key") or cfg["api_key"]
    if not key:
        raise ValueError("请先在设置里填写向量 Key，或填写对话 Key")
    return cfg.get("embedding_base_url") or cfg["base_url"], key, cfg.get("embedding_model") or "text-embedding-3-small"


_EMBED_FAIL_TTL = 600
_embed_fail: dict[str, tuple[float, str]] = {}
_HARD_EMBED = (
    "not supported",
    "does not exist",
    "invalid model",
    "unknown model",
    "incorrect api key",
    "unauthorized",
    "401",
    "403",
    "404",
)


def embed_blocked() -> str:
    """当前向量模型刚失败过，还在冷却。有原因就返回原因。"""

    item = _embed_fail.get(embedding_profile())
    if not item:
        return ""
    ts, message = item
    if time.time() - ts > _EMBED_FAIL_TTL:
        _embed_fail.pop(embedding_profile(), None)
        return ""
    return message


def clear_embed_fail() -> None:
    """改过向量设置后清掉失败记录，下次提问再试。"""

    _embed_fail.clear()


def _mark_embed_fail(exc: BaseException) -> None:
    text = str(exc).replace("\n", " ").strip()[:160]
    _embed_fail[embedding_profile()] = (time.time(), text or "向量失败")


def _is_hard_embed_error(exc: BaseException) -> bool:
    text = str(exc).lower()
    return any(word in text for word in _HARD_EMBED)


def has_embed_key() -> bool:
    """有没有配向量 Key。不看失败冷却，供“待索引”计数用。"""

    cfg = load_llm()
    return bool(cfg.get("embedding_api_key") or cfg.get("api_key"))


def can_embed() -> bool:
    """有向量 Key 或对话 Key 就能算向量。刚失败过先不试。"""

    if not has_embed_key():
        return False
    return not embed_blocked()


def _embed_once(texts: list[str], timeout: float) -> list[list[float]]:
    """调一次向量接口。一段就按字符串传，避免有的中转站不吃数组。"""

    base_url, key, model = _embedding_auth()
    url = _embeddings_url(base_url)
    payload = {
        "model": model,
        "input": texts[0] if len(texts) == 1 else texts,
    }
    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }
    res = _post(url, timeout=timeout, json=payload, headers=headers, timeout_message="向量请求超时，请稍后再试。")
    if res.status_code >= 400:
        raise ValueError(f"向量接口返回 {res.status_code}：{res.text[:180]}")
    data = res.json()
    try:
        items = sorted(data["data"], key=lambda item: int(item.get("index") or 0))
        return [list(item["embedding"]) for item in items]
    except Exception as exc:
        raise ValueError("向量接口返回格式不对") from exc


def embed_texts(texts: list[str], timeout: float = 90) -> list[list[float]]:
    """把几段文字变成向量。一次多段失败就改成一段一段算；模型不可用则立刻停。"""

    blocked = embed_blocked()
    if blocked:
        raise ValueError(blocked)
    cleaned = [item.strip() for item in texts if (item or "").strip()]
    if not cleaned:
        return []
    out: list[list[float]] = []
    size = 8 if len(cleaned) > 1 else 1
    index = 0
    while index < len(cleaned):
        batch = cleaned[index : index + size]
        try:
            vectors = _embed_once(batch, timeout)
        except ValueError as exc:
            if size > 1 and not _is_hard_embed_error(exc):
                size = 1
                continue
            _mark_embed_fail(exc)
            raise
        if len(vectors) != len(batch):
            if size > 1:
                size = 1
                continue
            exc = ValueError("向量条数对不上")
            _mark_embed_fail(exc)
            raise exc
        out.extend(vectors)
        index += len(batch)
    _embed_fail.pop(embedding_profile(), None)
    return out


def _completions_url(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/chat/completions"):
        return url
    if url.endswith("/v1"):
        return f"{url}/chat/completions"
    return f"{url}/v1/chat/completions"


def chat_complete(messages: list[dict[str, Any]], timeout: float = 90) -> str:
    """发一轮对话，返回助手文字。"""

    cfg = load_llm()
    if not cfg["api_key"]:
        raise ValueError("请先在设置里填写 AI Key")
    if not cfg["model"]:
        raise ValueError("请先在设置里填写模型名")

    url = _completions_url(cfg["base_url"])
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0.6,
    }
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
    }
    res = _post(url, timeout=timeout, json=payload, headers=headers, timeout_message="AI 请求超时，请稍后再试。")
    if res.status_code >= 400:
        text = res.text[:300]
        raise ValueError(f"AI 接口返回 {res.status_code}：{text}")

    data = res.json()
    try:
        content = data["choices"][0]["message"]["content"]
    except Exception as exc:
        raise ValueError("AI 返回格式不对") from exc
    return str(content or "").strip()


def _stream_delta(obj: dict[str, Any]) -> str:
    choices = obj.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    first = choices[0] if isinstance(choices[0], dict) else {}
    delta = first.get("delta") if isinstance(first.get("delta"), dict) else {}
    return str(delta.get("content") or "")


def _iter_chat_stream(url: str, payload: dict[str, Any], headers: dict[str, str], timeout: float, verify) -> Iterator[str]:
    """读兼容 OpenAI 的流式接口，一段段吐字。"""

    with httpx.Client(timeout=httpx.Timeout(timeout, connect=20), verify=verify, follow_redirects=True) as client:
        with client.stream("POST", url, json=payload, headers=headers) as res:
            if res.status_code >= 400:
                text = res.read().decode("utf-8", errors="replace")[:300]
                raise ValueError(f"AI 接口返回 {res.status_code}：{text}")
            for raw in res.iter_lines():
                line = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
                line = line.strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if not data or data == "[DONE]":
                    if data == "[DONE]":
                        return
                    continue
                try:
                    obj = json.loads(data)
                except json.JSONDecodeError:
                    continue
                if not isinstance(obj, dict):
                    continue
                piece = _stream_delta(obj)
                if piece:
                    yield piece


def chat_complete_stream(messages: list[dict[str, Any]], timeout: float = 90) -> Iterator[str]:
    """流式对话，一段段返回助手文字。"""

    cfg = load_llm()
    if not cfg["api_key"]:
        raise ValueError("请先在设置里填写 AI Key")
    if not cfg["model"]:
        raise ValueError("请先在设置里填写模型名")

    url = _completions_url(cfg["base_url"])
    payload = {
        "model": cfg["model"],
        "messages": messages,
        "temperature": 0.6,
        "stream": True,
    }
    headers = {
        "Authorization": f"Bearer {cfg['api_key']}",
        "Content-Type": "application/json",
        "Accept": "text/event-stream",
    }
    last: Exception | None = None
    got = False
    for verify in (_ssl_context(), False):
        try:
            for piece in _iter_chat_stream(url, payload, headers, timeout, verify):
                got = True
                yield piece
            return
        except ValueError:
            raise
        except Exception as exc:
            last = exc
            if got or not _is_ssl_break(exc):
                break
            time.sleep(0.8)
    text = str(last).lower() if last else ""
    if "timeout" in text or "timed out" in text:
        raise ValueError("AI 请求超时，请稍后再试。") from last
    raise ValueError(f"AI 请求失败：{last}") from last


def _images_root(base_url: str) -> str:
    url = base_url.rstrip("/")
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")]
    if url.endswith("/v1"):
        return url
    return f"{url}/v1"


def image_edit(
    prompt: str,
    images: list[bytes],
    size: str = "1024x1024",
    timeout: float = 180,
    sizes: list[str] | None = None,
    qualities: list[str] | None = None,
) -> bytes:
    """按参考图改图 / 生图，走兼容 OpenAI 的 images 接口。"""

    base_url, api_key, model = _image_auth()
    root = _images_root(base_url)
    headers = {"Authorization": f"Bearer {api_key}"}
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    for index, raw in enumerate(images[:5]):
        files.append(("image[]", (f"ref-{index + 1}.jpg", _shrink_image(raw), "image/jpeg")))
    size_list: list[str] = []
    for item in (*(sizes or []), size, "1024x1024"):
        if item and item not in size_list:
            size_list.append(item)
    quality_list = [item for item in (qualities or []) if item] + [""]
    last_error = ""
    for current in size_list:
        stop_sizes = False
        for quality in quality_list:
            data = {"model": model, "prompt": prompt, "size": current, "response_format": "b64_json"}
            if quality:
                data["quality"] = quality
            try:
                res = _post(f"{root}/images/edits", timeout=timeout, data=data, files=files, headers=headers)
            except Exception as exc:
                last_error = str(exc)
                continue
            if res.status_code < 400:
                return _read_image_bytes(res.json())
            last_error = res.text[:300]
            if res.status_code != 400:
                stop_sizes = True
                break
        if stop_sizes:
            break
    files_single = [("image", (name, blob, mime)) for _, (name, blob, mime) in files]
    data = {"model": model, "prompt": prompt, "size": "1024x1024", "response_format": "b64_json"}
    try:
        res = _post(f"{root}/images/edits", timeout=timeout, data=data, files=files_single, headers=headers)
        if res.status_code < 400:
            return _read_image_bytes(res.json())
        last_error = res.text[:300]
    except Exception as exc:
        last_error = str(exc)
    raise ValueError(f"生图失败：{last_error or '接口不可用'}。请再试一次，或先关掉风格少传几张图。")


def image_generate(prompt: str, size: str = "1024x1024", timeout: float = 120) -> bytes:
    """只按文字生图。"""

    base_url, api_key, model = _image_auth()
    root = _images_root(base_url)
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "prompt": prompt, "size": size, "response_format": "b64_json", "n": 1}
    res = _post(f"{root}/images/generations", timeout=timeout, json=payload, headers=headers)
    if res.status_code >= 400:
        raise ValueError(f"生图失败：{res.text[:300]}")
    return _read_image_bytes(res.json())


def _read_image_bytes(data: dict[str, Any]) -> bytes:
    import base64

    try:
        item = data["data"][0]
    except Exception as exc:
        raise ValueError("生图返回格式不对") from exc
    encoded = item.get("b64_json")
    if encoded:
        return base64.b64decode(encoded)
    url = item.get("url")
    if url:
        with httpx.Client(timeout=60) as client:
            res = client.get(url)
        if res.status_code >= 400:
            raise ValueError("生图下载失败")
        return res.content
    raise ValueError("生图没有返回图片")
