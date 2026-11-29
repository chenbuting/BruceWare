"""进程内向量索引：把切片向量缓存在内存，避免每次提问重新解析 JSON。

有 numpy 时用矩阵乘法；没有就退回逐条点积。写入切片后调用 invalidate。
"""

from __future__ import annotations

import json
import math

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.kb.models import KbChunk

try:
    import numpy as np
except Exception:  # pragma: no cover - 没装 numpy 也能跑
    np = None  # type: ignore[assignment]

_CACHE: dict[tuple[int, str], tuple[list[int], list[int], list[str], object]] = {}
_MAX_KEYS = 2


def _build(db: Session, library_id: int, profile: str):
    rows = db.execute(
        select(
            KbChunk.document_id,
            KbChunk.chunk_index,
            KbChunk.text,
            KbChunk.embedding,
        ).where(
            KbChunk.library_id == library_id,
            KbChunk.profile == profile,
        )
    ).all()
    docs: list[int] = []
    indexes: list[int] = []
    texts: list[str] = []
    vectors: list[list[float]] = []
    dim = 0
    for row in rows:
        try:
            vec = json.loads(row.embedding or "")
        except json.JSONDecodeError:
            continue
        if not isinstance(vec, list) or not vec:
            continue
        if dim and len(vec) != dim:
            continue
        dim = len(vec)
        docs.append(int(row.document_id))
        indexes.append(int(row.chunk_index))
        texts.append(row.text or "")
        vectors.append([float(item) for item in vec])
    if not vectors:
        return docs, indexes, texts, []
    if np is not None:
        matrix = np.asarray(vectors, dtype=np.float32)
        norms = np.linalg.norm(matrix, axis=1)
        norms[norms == 0] = 1.0
        matrix = matrix / norms[:, None]
        return docs, indexes, texts, matrix
    matrix: list[list[float]] = []
    for vec in vectors:
        norm = math.sqrt(sum(item * item for item in vec)) or 1.0
        matrix.append([item / norm for item in vec])
    return docs, indexes, texts, matrix


def _get(db: Session, library_id: int, profile: str):
    key = (int(library_id), profile)
    hit = _CACHE.get(key)
    if hit is not None:
        return hit
    built = _build(db, library_id, profile)
    if len(_CACHE) >= _MAX_KEYS:
        _CACHE.pop(next(iter(_CACHE)), None)
    _CACHE[key] = built
    return built


def invalidate(library_id: int | None = None) -> None:
    """切片或向量变了就清掉缓存。传库 id 只清这个库。"""

    if library_id is None:
        _CACHE.clear()
        return
    for key in [item for item in _CACHE if item[0] == int(library_id)]:
        _CACHE.pop(key, None)


def cache_info() -> dict:
    return {
        "keys": len(_CACHE),
        "chunks": sum(len(item[0]) for item in _CACHE.values()),
    }


def search(
    db: Session,
    library_id: int,
    profile: str,
    query_vec: list[float],
    doc_ids: set[int] | None,
) -> list[tuple[int, int, float, str]]:
    """返回 (资料 id, 段号, 余弦分, 正文)。调用方自己分组取前几段。"""

    if not query_vec:
        return []
    if doc_ids is not None and not doc_ids:
        return []
    docs, indexes, texts, matrix = _get(db, library_id, profile)
    if not docs:
        return []
    allowed = None if doc_ids is None else {int(item) for item in doc_ids}
    if np is not None and isinstance(matrix, np.ndarray):
        if matrix.shape[1] != len(query_vec):
            return []
        query = np.asarray(query_vec, dtype=np.float32)
        norm = float(np.linalg.norm(query)) or 1.0
        scores = matrix @ (query / norm)
        out: list[tuple[int, int, float, str]] = []
        for index, doc_id in enumerate(docs):
            if allowed is not None and doc_id not in allowed:
                continue
            out.append((doc_id, indexes[index], float(scores[index]), texts[index]))
        return out
    norm = math.sqrt(sum(item * item for item in query_vec)) or 1.0
    query = [item / norm for item in query_vec]
    out = []
    for index, vec in enumerate(matrix):  # type: ignore[arg-type]
        doc_id = docs[index]
        if allowed is not None and doc_id not in allowed:
            continue
        if len(vec) != len(query):
            continue
        score = sum(left * right for left, right in zip(query, vec))
        out.append((doc_id, indexes[index], score, texts[index]))
    return out
