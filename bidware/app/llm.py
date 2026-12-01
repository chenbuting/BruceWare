"""调用兼容 OpenAI 的对话接口。地址、密钥、模型名都在本机设置里。"""

from __future__ import annotations

import httpx

from app.config import model_settings, phrase


def complete(user_text: str) -> str:
    """发一段提示词，返回模型正文。没配模型就直接说明。"""

    cfg = model_settings()
    if not cfg["base_url"] or not cfg["api_key"] or not cfg["model"]:
        raise ValueError(phrase("no_model"))
    url = cfg["base_url"].rstrip("/") + str(cfg["chat_path"] or "")
    payload = {
        "model": cfg["model"],
        "temperature": cfg["temperature"],
        "messages": [
            {"role": "system", "content": phrase("system")},
            {"role": "user", "content": user_text},
        ],
    }
    headers = {"Authorization": f"Bearer {cfg['api_key']}"}
    timeout = httpx.Timeout(float(cfg["timeout_seconds"]), connect=20)
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            response = client.post(url, headers=headers, json=payload)
    except httpx.TimeoutException as exc:
        raise ValueError("模型超时，请稍后重试，或在设置里把超时调大") from exc
    except httpx.HTTPError as exc:
        raise ValueError(f"模型请求失败：{exc}") from exc
    if response.status_code >= 400:
        detail = response.text.strip().replace("\n", " ")
        if len(detail) > 300:
            detail = detail[:300]
        raise ValueError(f"模型返回 {response.status_code}：{detail}")
    try:
        body = response.json()
        return str(body["choices"][0]["message"]["content"] or "").strip()
    except Exception as exc:
        raise ValueError("模型没有返回可用正文") from exc
