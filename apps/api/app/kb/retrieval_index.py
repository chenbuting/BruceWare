"""SQLite 检索索引：关键词用 FTS5，非 SQLite / 无 FTS5 时返回 None，调用方退回逐篇打分。

中文按单字空格写入，查询用相邻两字的短语，避免 FTS5 把整段中文当成一个词。
"""

from __future__ import annotations

import re

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.kb.models import KbDocument
from app.kb.search import search_terms

_TABLE = "kb_docs_fts"
# 不满 300 份仍走逐篇打分。命中后按名次写成挨近的分，一份长资料不会把后面的挤掉。
# 固定问句里全文比逐篇少对一句。门槛先留着。299 份和 300 份走的路不一样。
_FTS_MIN_DOCS = 300


def _dialect(db: Session) -> str:
    try:
        return str(db.get_bind().dialect.name)
    except Exception:
        return ""


def _spaced(value: str) -> str:
    """中文逐字分开，英文和数字保持原样。"""

    chars: list[str] = []
    for char in value or "":
        if "一" <= char <= "鿿":
            chars.append(char)
            chars.append(" ")
        else:
            chars.append(char)
    return "".join(chars)


def _ensure(db: Session) -> bool:
    if _dialect(db) != "sqlite":
        return False
    try:
        db.execute(
            text(
                f"CREATE VIRTUAL TABLE IF NOT EXISTS {_TABLE} USING fts5("
                "title, tags, body, library_id UNINDEXED, document_id UNINDEXED, "
                "tokenize='unicode61')"
            )
        )
        return True
    except Exception:
        return False


def _match_query(question: str) -> str:
    """把问句拆成 FTS5 短语。中文写成「合 同」这样的相邻字短语。"""

    terms = search_terms(question)
    phrases: list[str] = []
    for term in sorted(terms, key=lambda item: (-len(item), item)):
        value = term.strip()
        if not value:
            continue
        if re.fullmatch(r"[a-z0-9_]+", value):
            body = value
        else:
            body = " ".join(value)
        phrases.append('"' + body.replace('"', '""') + '"')
        if len(phrases) >= 24:
            break
    return " OR ".join(phrases)


def _insert(db: Session, row: KbDocument) -> None:
    if not row.id:
        return
    db.execute(
        text(
            f"INSERT INTO {_TABLE}(rowid, title, tags, body, library_id, document_id) "
            "VALUES (:id, :title, :tags, :body, :lib, :doc)"
        ),
        {
            "id": int(row.id),
            "title": _spaced(row.title or ""),
            "tags": _spaced(row.tags or ""),
            "body": _spaced(row.search_text or ""),
            "lib": int(row.library_id),
            "doc": int(row.id),
        },
    )


def active_fts_aligned(db: Session, library_id: int) -> bool:
    """未停用的资料是否都在全文索引里。

    索引表没有停用这一列，所以按资料 id 数，不数表的总行数。
    不是 SQLite 时没法建这张表，当作不用重建。
    """

    if not _ensure(db):
        return True
    active_ids = [
        int(item)
        for item in db.scalars(
            select(KbDocument.id).where(
                KbDocument.library_id == library_id,
                KbDocument.disabled == 0,
            )
        ).all()
    ]
    if not active_ids:
        return True
    try:
        found = db.execute(
            text(f"SELECT document_id FROM {_TABLE} WHERE library_id = :lib"),
            {"lib": int(library_id)},
        ).all()
    except Exception:
        return False
    have = {int(row[0]) for row in found}
    return all(item in have for item in active_ids)


def sync_document_fts(db: Session, row: KbDocument) -> None:
    """资料正文/标题/标签变了就重写这一行。失败不影响主流程。"""

    if not _ensure(db):
        return
    try:
        db.execute(text(f"DELETE FROM {_TABLE} WHERE rowid = :id"), {"id": int(row.id)})
        _insert(db, row)
    except Exception:
        return


def rebuild_library_fts(db: Session, library_id: int, rows: list[KbDocument] | None = None) -> bool:
    """整库重建关键词索引。第一次提问或导入备份后会走一次。"""

    if not _ensure(db):
        return False
    if rows is None:
        rows = list(
            db.scalars(
                select(KbDocument).where(
                    KbDocument.library_id == library_id,
                    KbDocument.disabled == 0,
                )
            ).all()
        )
    try:
        db.execute(text(f"DELETE FROM {_TABLE} WHERE library_id = :lib"), {"lib": int(library_id)})
        for row in rows:
            if getattr(row, "disabled", 0):
                continue
            _insert(db, row)
        db.commit()
        return True
    except Exception:
        db.rollback()
        return False


def keyword_scores(
    db: Session,
    library_id: int,
    question: str,
    rows: list[KbDocument],
    min_docs: int | None = None,
) -> dict[int, float] | None:
    """返回 {资料 id: 0~1}。索引不可用或份数太少时返回 None，让调用方退回逐篇打分。

    全文索引负责找出有这些词的资料。分数按名次挨着写：第 1 名 1.0，后面每名少 0.03，最低 0.1。
    前几名分差很小，断崖不会只留下一份很长的资料。
    min_docs 只给测试和基准用来强制走 FTS。平时不传，用 _FTS_MIN_DOCS。
    """

    if not question.strip() or not rows:
        return {}
    doc_ids = {int(row.id) for row in rows if not getattr(row, "disabled", 0) and row.id}
    if not doc_ids:
        return {}
    need = _FTS_MIN_DOCS if min_docs is None else max(1, int(min_docs))
    if len(doc_ids) < need:
        return None
    if not _ensure(db):
        return None
    try:
        indexed = int(
            db.execute(
                text(f"SELECT COUNT(*) FROM {_TABLE} WHERE library_id = :lib"),
                {"lib": int(library_id)},
            ).scalar()
            or 0
        )
        # 索引不齐就退回逐篇打分。补索引只在点「索引」时做，不在这次提问里建。
        if indexed < len(doc_ids):
            return None
    except Exception:
        return None
    match = _match_query(question)
    if not match:
        return {}
    try:
        found = db.execute(
            text(
                f"SELECT rowid, bm25({_TABLE}, 1.4, 1.8, 1.0) AS score "
                f"FROM {_TABLE} WHERE {_TABLE} MATCH :q AND library_id = :lib "
                "ORDER BY score LIMIT 100"
            ),
            {"q": match, "lib": int(library_id)},
        ).all()
    except Exception:
        return None
    scores: dict[int, float] = {}
    for index, (document_id, _score) in enumerate(found):
        doc_id = int(document_id)
        if doc_id in doc_ids:
            # 名次挨着给分。不用逐篇分，避免一份长资料和短资料被断崖切开。
            scores[doc_id] = max(0.1, 1.0 - index * 0.03)
    return scores


def delete_document_fts(db: Session, document_id: int) -> None:
    if not _ensure(db):
        return
    try:
        db.execute(text(f"DELETE FROM {_TABLE} WHERE rowid = :id"), {"id": int(document_id)})
    except Exception:
        return


def delete_library_fts(db: Session, library_id: int) -> None:
    if not _ensure(db):
        return
    try:
        db.execute(text(f"DELETE FROM {_TABLE} WHERE library_id = :lib"), {"lib": int(library_id)})
    except Exception:
        return


def delete_all_fts(db: Session) -> None:
    if not _ensure(db):
        return
    try:
        db.execute(text(f"DELETE FROM {_TABLE}"))
    except Exception:
        return
