"""知识库规则：回答风格、白话规则，以及这个库自己的叫法和换份词。"""

from __future__ import annotations

import json
import re

from app.kb.models import KbLibrary

MODES = {"strict", "loose"}
VISION_ENGINES = {"vision", "ocr"}
AUDIT_MODES = {"off", "rules"}


def _audit_mode_of(raw) -> str:
    value = str(raw or "rules").strip()
    return value if value in AUDIT_MODES else "rules"


def _vision_engine_of(raw) -> str:
    value = str(raw or "vision").strip()
    return value if value in VISION_ENGINES else "vision"


def parse_policy(row: KbLibrary) -> dict:
    """读库规则。缺省：关 Wiki、严格出处、没有额外规则。"""

    default = {
        "wiki_enabled": False,
        "wiki_learn": False,
        "vision_enabled": False,
        "vision_engine": "vision",
        "evidence_mode": "strict",
        "rule": "",
        "text_limit": 20000,
        "sheet_limit": 40000,
        "sheet_rows": 500,
        "clean_collapse": True,
        "chunk_size": 400,
        "chunk_overlap": 60,
        "max_chunks": 40,
        "vector_enabled": True,
        "link_enabled": False,
        "link_hops": 3,
        "audit_mode": "rules",
        "auto_index_on_upload": False,
        "aliases": [],
        "split_words": [],
        "id_labels": [],
    }
    raw = (row.policy_json or "").strip()
    if not raw:
        return default
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return default
    if not isinstance(data, dict):
        return default
    mode = str(data.get("evidence_mode") or "strict")
    if mode not in MODES:
        mode = "strict"
    wiki_enabled = bool(data.get("wiki_enabled"))
    return {
        "wiki_enabled": wiki_enabled,
        "wiki_learn": wiki_enabled and bool(data.get("wiki_learn")),
        "vision_enabled": bool(data.get("vision_enabled")),
        "vision_engine": _vision_engine_of(data.get("vision_engine")),
        "evidence_mode": mode,
        "rule": str(data.get("rule") or "").strip()[:500],
        "text_limit": _bounded(data.get("text_limit"), 20000, 1000, 100000),
        "sheet_limit": _bounded(data.get("sheet_limit"), 40000, 1000, 200000),
        "sheet_rows": _bounded(data.get("sheet_rows"), 500, 20, 5000),
        "clean_collapse": _flag(data, "clean_collapse", True),
        "chunk_size": _chunk_size(data.get("chunk_size")),
        "chunk_overlap": _chunk_overlap(data.get("chunk_overlap"), _chunk_size(data.get("chunk_size"))),
        "max_chunks": _bounded(data.get("max_chunks"), 40, 5, 200),
        "vector_enabled": _flag(data, "vector_enabled", True),
        "link_enabled": _flag(data, "link_enabled", False),
        "link_hops": _bounded(data.get("link_hops"), 3, 1, 8),
        "audit_mode": _audit_mode_of(data.get("audit_mode")),
        "auto_index_on_upload": _flag(data, "auto_index_on_upload", False),
        "aliases": _aliases_of(data.get("aliases")),
        "split_words": _split_words_of(data.get("split_words")),
        "id_labels": _split_words_of(data.get("id_labels")),
    }


def aliases_from_text(raw: str) -> list[dict]:
    """把输入框里的「简称=全称」收成列表。一行一条，多种叫法用逗号分开。"""

    items: list[dict] = []
    seen: set[str] = set()
    text = (raw or "").replace("；", "\n").replace(";", "\n")
    for line in text.splitlines():
        line = line.strip()
        if not line or ("=" not in line and "＝" not in line):
            continue
        left, right = re.split(r"[=＝]", line, maxsplit=1)
        word = left.strip()[:40]
        if not word:
            continue
        key = word.lower()
        if key in seen:
            continue
        seen.add(key)
        means: list[str] = []
        for part in re.split(r"[,，、|]", right):
            name = part.strip()[:40]
            if not name or name.lower() == key or name in means:
                continue
            means.append(name)
            if len(means) >= 8:
                break
        items.append({"word": word, "means": means})
        if len(items) >= 30:
            break
    return items


def split_words_from_text(raw: str) -> list[str]:
    """把换份词收成列表。换行、逗号都可以。"""

    words: list[str] = []
    for part in re.split(r"[\n,，、;；|]", raw or ""):
        word = part.strip()[:20]
        if not word or word in words:
            continue
        words.append(word)
        if len(words) >= 20:
            break
    return words


def aliases_to_text(items: list) -> str:
    """列表写回输入框：一行一条。"""

    lines: list[str] = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        word = str(item.get("word") or "").strip()
        if not word:
            continue
        means = [str(name).strip() for name in item.get("means") or [] if str(name).strip()]
        lines.append(f"{word}={'，'.join(means)}" if means else word)
    return "\n".join(lines)


def split_words_to_text(words: list) -> str:
    """换份词写回输入框，一行一个。"""

    return "\n".join(str(word).strip() for word in words or [] if str(word).strip())


def _aliases_of(raw) -> list[dict]:
    """库规则里的说法对照。字符串按输入框解析，列表再清一遍。"""

    if isinstance(raw, str):
        return aliases_from_text(raw)
    if not isinstance(raw, list):
        return []
    lines = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        word = str(item.get("word") or "").strip()
        means = "，".join(str(name).strip() for name in item.get("means") or [])
        if word:
            lines.append(f"{word}={means}" if means else word)
    return aliases_from_text("\n".join(lines))


def _split_words_of(raw) -> list[str]:
    """库规则里的换份词。没填就是空，不自带封面这类词。"""

    if isinstance(raw, str):
        return split_words_from_text(raw)
    if isinstance(raw, list):
        return split_words_from_text("\n".join(str(item) for item in raw))
    return []


def _bounded(raw, default: int, low: int, high: int) -> int:
    """没填或填坏了就用默认。超出范围就收到边界里。"""

    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < low:
        return low
    if value > high:
        return high
    return value


def _flag(data: dict, key: str, default: bool) -> bool:
    if key not in data:
        return default
    return bool(data.get(key))


def _chunk_size(raw) -> int:
    """切片长度。没填或填坏了就用 400。"""

    try:
        value = int(raw)
    except (TypeError, ValueError):
        return 400
    if value < 80:
        return 80
    if value > 2000:
        return 2000
    return value


def _chunk_overlap(raw, size: int) -> int:
    """重叠字数。不能大于等于切片长度，避免切段停不住。"""

    try:
        value = int(raw)
    except (TypeError, ValueError):
        value = 60
    if value < 0:
        value = 0
    if value >= size:
        return max(0, size // 5)
    return value


def dump_policy(
    wiki_enabled: bool,
    evidence_mode: str,
    rule: str,
    wiki_learn: bool = False,
    vision_enabled: bool = False,
    vision_engine: str = "vision",
    chunk_size: int = 400,
    chunk_overlap: int = 60,
    text_limit: int = 20000,
    sheet_limit: int = 40000,
    sheet_rows: int = 500,
    clean_collapse: bool = True,
    max_chunks: int = 40,
    vector_enabled: bool = True,
    link_enabled: bool = False,
    link_hops: int = 3,
    audit_mode: str = "rules",
    auto_index_on_upload: bool = False,
    aliases: str = "",
    split_words: str = "",
    id_labels: str = "",
) -> str:
    """写成 policy_json。Wiki 关着时不跟着提问更新。识图默认关。关联补查默认关。"""

    mode = evidence_mode if evidence_mode in MODES else "strict"
    enabled = bool(wiki_enabled)
    size = _chunk_size(chunk_size)
    return json.dumps(
        {
            "wiki_enabled": enabled,
            "wiki_learn": enabled and bool(wiki_learn),
            "vision_enabled": bool(vision_enabled),
            "vision_engine": _vision_engine_of(vision_engine),
            "evidence_mode": mode,
            "rule": (rule or "").strip()[:500],
            "text_limit": _bounded(text_limit, 20000, 1000, 100000),
            "sheet_limit": _bounded(sheet_limit, 40000, 1000, 200000),
            "sheet_rows": _bounded(sheet_rows, 500, 20, 5000),
            "clean_collapse": bool(clean_collapse),
            "chunk_size": size,
            "chunk_overlap": _chunk_overlap(chunk_overlap, size),
            "max_chunks": _bounded(max_chunks, 40, 5, 200),
            "vector_enabled": bool(vector_enabled),
            "link_enabled": bool(link_enabled),
            "link_hops": _bounded(link_hops, 3, 1, 8),
            "audit_mode": _audit_mode_of(audit_mode),
            "auto_index_on_upload": bool(auto_index_on_upload),
            "aliases": aliases_from_text(aliases),
            "split_words": split_words_from_text(split_words),
            "id_labels": split_words_from_text(id_labels),
        },
        ensure_ascii=False,
    )


def resolve_mode(policy_mode: str, override: str | None) -> str:
    """当次覆盖优先，否则用库规则。"""

    if override in MODES:
        return override
    return policy_mode if policy_mode in MODES else "strict"
