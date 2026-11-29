"""显式索引：把一份资料切好、算好向量，并把状态写回资料行。

提问路径只读这些状态，不再在这里做维护。
"""

from __future__ import annotations

from sqlalchemy import update
from sqlalchemy.orm import Session

from app.core.ai import has_embed_key
from app.kb.assets import rebuild_search_text
from app.kb.models import KbDocument
from app.kb.vector import embed_current_chunks, index_document, list_chunks, retile_chunks

# 需要再索引一次的状态。"" 是旧库还没回填的。
PENDING_STATES = ("", "text_ready", "chunk_ready", "stale_vector", "failed")


def refresh_stats(db: Session, row: KbDocument) -> None:
    """按现有切片回写份数、字数和总字数。"""

    chunks = list_chunks(db, row.id)
    row.chunk_count = len(chunks)
    row.indexed_chars = sum(len(item.text or "") for item in chunks)
    row.total_chars = len((row.search_text or "").strip())


def run_index(db: Session, row: KbDocument, force: bool = True) -> tuple[str, str]:
    """显式索引一份。返回 (索引状态, 原状态码)。"""

    rebuild_search_text(db, row)
    if not (row.search_text or "").strip():
        row.index_state = "failed"
        row.index_error = "还没有可索引的正文，请先解析或清洗。"
        return row.index_state, "failed"

    status = index_document(db, row, force=force)
    # 有手改过的切片时不整份重切，只给现有切片补向量。
    if status == "skipped_edited":
        status = embed_current_chunks(db, row)
    # 没填 Key 或按旧做法跳过了向量时，至少把片切好，让关键词能用。
    if status in {"no_key", "skipped"} and not list_chunks(db, row.id):
        retile_chunks(db, row)

    chunks = list_chunks(db, row.id)
    refresh_stats(db, row)
    if status.startswith("failed"):
        row.index_state = "failed"
        detail = status.split(":", 1)[1].strip() if ":" in status else ""
        row.index_error = (detail or "索引没做成")[:200]
    elif status == "no_key":
        row.index_state = "chunk_ready"
        row.index_error = (
            "向量接口暂时不可用，稍后再试。"
            if has_embed_key()
            else "还没填 AI Key，只切了片。"
        )
    elif status in {"skipped", "skipped_edited"}:
        has_vec = bool(chunks) and all((item.embedding or "").strip() not in {"", "[]"} for item in chunks)
        row.index_state = "vector_ready" if has_vec else "chunk_ready"
        row.index_error = ""
    else:
        row.index_state = "vector_ready"
        row.index_error = ""
    return row.index_state, status


def mark_all_stale(db: Session) -> None:
    """换了向量模型或地址后，已向量好的资料都要重算。"""

    db.execute(
        update(KbDocument)
        .where(KbDocument.index_state == "vector_ready")
        .values(index_state="stale_vector", index_error="向量模型变了，需要重算。")
    )
    db.commit()


def state_hint(state: str) -> str:
    """给页面看的一句状态说明。"""

    if state == "vector_ready":
        return "已索引：关键词和向量都能用。"
    if state == "chunk_ready":
        return "已切片，向量还没算；提问只按关键词找。"
    if state == "stale_vector":
        return "正文或向量模型变了，需要重算。"
    if state == "failed":
        return "索引没做成，可以重试。"
    return "还没索引；提问只能按已抽出的正文找。"
