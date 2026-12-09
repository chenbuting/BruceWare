"""知识库切片：把洗干净的正文切成段。"""

import re

from app.kb.clean import clean_text

_CHUNK_SIZE = 400
_CHUNK_OVERLAP = 60
_MAX_CHUNKS = 40


def split_chunks(
    text: str,
    size: int = _CHUNK_SIZE,
    overlap: int = _CHUNK_OVERLAP,
    limit: int = _MAX_CHUNKS,
    collapse: bool = True,
) -> list[str]:
    """按字数切段，相邻留一点重叠。不传参数时就是现在这套：400 字、重叠 60。"""

    body = clean_text(text) if collapse else (text or "").strip()
    if not body:
        return []
    size = size if size >= 50 else _CHUNK_SIZE
    overlap = overlap if overlap >= 0 else _CHUNK_OVERLAP
    if overlap >= size:
        overlap = 0
    if len(body) <= size:
        return [body]
    parts: list[str] = []
    start = 0
    # limit 小于等于 0 时一直切到正文结束
    while start < len(body) and (limit <= 0 or len(parts) < limit):
        parts.append(body[start : start + size])
        start += size - overlap
    return parts


def split_document_chunks(
    text: str,
    size: int = _CHUNK_SIZE,
    overlap: int = _CHUNK_OVERLAP,
    limit: int = _MAX_CHUNKS,
    collapse: bool = True,
) -> list[str]:
    """有表格就按表格切，没有表格就按原来的字数切。"""

    body = (text or "").strip()
    if not body:
        return []
    if "【表格】" not in body and not _has_table_lines(body):
        return split_chunks(body, size=size, overlap=overlap, limit=limit, collapse=collapse)
    blocks = [item.strip() for item in re.split(r"\n\s*\n", body) if item.strip()]
    if len(blocks) == 1 and "【表格】" not in blocks[0] and not _has_table_lines(blocks[0]):
        return split_chunks(body, size=size, overlap=overlap, limit=limit, collapse=collapse)
    parts: list[str] = []
    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if lines and (lines[0] == "【表格】" or _has_table_lines(block)):
            parts.extend(_split_table(lines, size))
        else:
            parts.extend(split_chunks(block, size=size, overlap=overlap, limit=limit, collapse=collapse))
        if limit > 0 and len(parts) >= limit:
            return parts[:limit]
    return parts


def _has_table_lines(text: str) -> bool:
    """连续多行带格子分隔，才当成表格。"""

    lines = [line.strip() for line in (text or "").splitlines() if line.strip() and line.strip() != "【表格】"]
    if len(lines) < 2:
        return False
    hits = sum(1 for line in lines if " | " in line)
    return hits >= 2 and hits * 2 >= len(lines)


def _split_table(lines: list[str], size: int) -> list[str]:
    """一张表尽量放在一起。太长就按行切开，每段都带上表头。"""

    rows = [line for line in lines if line and line != "【表格】"]
    if not rows:
        return []
    piece_size = size if size >= 50 else _CHUNK_SIZE
    whole = "【表格】\n" + "\n".join(rows)
    if len(whole) <= piece_size:
        return [whole]
    header = rows[0]
    body = rows[1:] or rows
    chunks: list[str] = []
    current = [header]
    current_len = len(header)
    for row in body:
        extra = len(row) + 1
        if len(current) > 1 and current_len + extra > piece_size:
            chunks.append("【表格】\n" + "\n".join(current))
            current = [header, row]
            current_len = len(header) + extra
        else:
            current.append(row)
            current_len += extra
    if current:
        chunks.append("【表格】\n" + "\n".join(current))
    return chunks


def split_paragraphs(text: str, limit: int = _MAX_CHUNKS) -> list[str]:
    """按空行分段。没有空行时按每一行分。最多留 limit 段。"""

    body = (text or "").strip()
    if not body:
        return []
    parts = [item.strip() for item in body.split("\n\n") if item.strip()]
    if len(parts) <= 1:
        parts = [item.strip() for item in body.splitlines() if item.strip()]
    if limit <= 0:
        return parts
    return parts[:limit]


def split_whole(text: str, limit: int = 20000) -> list[str]:
    """整篇当成一段。"""

    body = (text or "").strip()
    if not body:
        return []
    return [body[:limit]]
