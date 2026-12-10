"""对某一份资料只做打开的那一个模块。解析、清洗、切片、向量互不连带。"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.kb.assets import list_doc_assets, ocr_for_search, ready_draft_rel, rebuild_search_text
from app.kb.chunk import split_document_chunks, split_paragraphs, split_whole
from app.kb.clean import CleanScriptError, _run_script, clean_document
from app.kb.extract import ParseChoiceError, extract_search_text, extract_sheet_grid, is_sheet_name
from app.kb.models import KbDocument
from app.kb.milvus_store import delete_document_vectors
from app.kb.pipeline import normalize_flow, remember_flow, remember_parsed, stored_flow
from app.kb.ready_fill import drop_draft_guide
from app.kb.store import abs_path
from app.kb.vector import clear_chunks, embed_current_chunks, has_edited_chunks, list_chunks, replace_chunk_texts

_HEAD_TEXT = 4000
_HEAD_SHEET = 8000
_HEAD_ROWS = 80
# 整理稿正文整份留下。普通导入仍用原来的 2 万字。
READY_TEXT_LIMIT = 100000
_STEPS = {"parse", "clean", "chunk", "vector"}


def apply_document_all(
    db: Session,
    row: KbDocument,
    raw: dict,
    on_step=None,
    stop_after: str = "vector",
    force: bool = False,
) -> tuple[str, list[dict]]:
    """按当前设置把解析、清洗、切片、向量依次做完。中途失败就停。

    stop_after="clean" 时只解析和清洗，切片和向量等用户显式点索引。
    """

    current = stored_flow(row) or normalize_flow(None)
    chosen = normalize_flow({**current, **raw})
    quality: list[dict] = []
    status = "failed"
    order = ("parse", "clean", "chunk", "vector")
    last = order.index(stop_after) if stop_after in order else len(order) - 1
    for step in order[: last + 1]:
        if on_step is not None:
            on_step(step)
        status, step_quality = apply_document_step(db, row, {**chosen, "step": step}, force=force)
        if step_quality:
            quality = step_quality
        if _flow_stopped(status):
            return status, quality
    if status == "updated":
        return "done", quality
    if status == "skipped":
        return "done_keywords", quality
    if status == "cleaned":
        return "cleaned", quality
    return status, quality


def _flow_stopped(status: str) -> bool:
    if status in {"failed", "skipped_edited"}:
        return True
    return status.startswith("failed") or status.startswith("parse_failed") or status.startswith("clean_failed")


def saved_parsed(row: KbDocument) -> str:
    """上次解析留下的正文。"""

    return _saved_parsed(row)


def apply_document_step(db: Session, row: KbDocument, raw: dict, force: bool = False) -> tuple[str, list[dict]]:
    """只做 raw 里的 step。清洗会带上每一类过了几条、挡了几条。"""

    step = str(raw.get("step") or "")
    if step not in _STEPS:
        return "failed", []
    current = stored_flow(row) or normalize_flow(None)
    chosen = normalize_flow({**current, **raw})
    quality: list[dict] = []
    if step == "parse":
        status = _parse(db, row, chosen)
    elif step == "clean":
        status, quality = _clean(db, row, chosen, force=force)
    elif step == "chunk":
        status = _chunk(db, row, chosen)
    else:
        status = _vector(db, row, chosen)
    if status != "failed":
        remember_flow(row, chosen)
    return status, quality


def _parse(db: Session, row: KbDocument, flow: dict) -> str:
    try:
        raw_text, _limit, _rows, data = _read_raw(row, flow)
    except ParseChoiceError as exc:
        return f"parse_failed:{exc}"
    if data is None:
        return "failed"
    source = str(flow.get("parse_script") or "").strip()
    if source:
        try:
            raw_text = _run_script(raw_text, source)
        except CleanScriptError as exc:
            return f"parse_failed:{exc}"
    raw_text = drop_draft_guide(raw_text)
    if not raw_text.strip():
        return "failed"
    remember_parsed(row, raw_text)
    if is_sheet_name(row.file_name):
        hint = str(flow.get("parse_hint") or "")
        mode = flow["parse"]
        grid = extract_sheet_grid(
            row.file_name,
            data,
            _rows,
            only_name=hint if mode == "sheet_name" else "",
            only_cols=hint if mode == "sheet_cols" else "",
            first_only=mode == "sheet_first",
        )
        if grid:
            row.sheet_json = grid
    return "parsed"


def _clean(db: Session, row: KbDocument, flow: dict, force: bool = False) -> tuple[str, list[dict]]:
    if row.clean_edited and not force:
        return "skipped_edited", []
    saved = _saved_parsed(row)
    limit = _body_limit(row, flow["parse"])
    if saved.strip():
        raw_text = saved
    else:
        try:
            raw_text, limit, _rows, data = _read_raw(row, flow)
        except ParseChoiceError as exc:
            return f"parse_failed:{exc}", []
        if data is None and not raw_text.strip():
            return "failed", []
    try:
        body, quality = clean_document(raw_text, flow["cleans"], flow["rules"], limit, flow.get("script") or "")
    except CleanScriptError as exc:
        return f"clean_failed:{exc}", []
    text = body.strip()[:limit]
    if not text:
        return "failed", []
    if (row.clean_text or "") != text:
        row.clean_text = text
        clear_chunks(db, row.id)
        row.embedding_profile = ""
        row.vector_stamp = ""
        row.index_state = "text_ready"
        row.chunk_count = 0
        row.indexed_chars = 0
    rebuild_search_text(db, row)
    row.total_chars = len(row.search_text or "")
    return "cleaned", quality


def _chunk(db: Session, row: KbDocument, flow: dict) -> str:
    if has_edited_chunks(db, row.id):
        return "skipped_edited"
    text = (row.search_text or "").strip()
    if not text:
        return "failed:还没有可切的正文"
    limit = _body_limit(row, flow["parse"])
    source = f"{row.title or ''} {row.tags or ''} {text}".strip()
    parts = _cut(source, flow, limit)
    if not parts:
        return "failed"
    replace_chunk_texts(db, row, parts, False)
    chunks = list_chunks(db, row.id)
    row.index_state = "chunk_ready" if chunks else "text_ready"
    row.index_error = ""
    row.chunk_count = len(chunks)
    row.indexed_chars = sum(len(item.text or "") for item in chunks)
    row.total_chars = len((row.search_text or "").strip())
    return "chunked"


def _vector(db: Session, row: KbDocument, flow: dict) -> str:
    chunks = list_chunks(db, row.id)
    if not chunks:
        row.index_state = "text_ready"
        return "failed:还没有切片"
    if not flow["vector"]:
        for item in chunks:
            item.embedding = ""
            item.profile = ""
        row.embedding_profile = ""
        row.vector_stamp = ""
        delete_document_vectors(row.id)
        row.index_state = "chunk_ready"
        row.index_error = ""
        return "skipped"
    status = embed_current_chunks(db, row)
    chunks = list_chunks(db, row.id)
    row.chunk_count = len(chunks)
    row.indexed_chars = sum(len(item.text or "") for item in chunks)
    row.total_chars = len((row.search_text or "").strip())
    if status.startswith("failed"):
        row.index_state = "failed"
        row.index_error = status[7:][:200] or "向量没算成"
    elif status == "updated":
        row.index_state = "vector_ready"
        row.index_error = ""
    else:
        row.index_state = "chunk_ready"
        row.index_error = "还没填 AI Key，只切了片。" if status == "no_key" else ""
    return status


def _read_raw(row: KbDocument, flow: dict) -> tuple[str, int, int, bytes | None]:
    """抽出还没清洗的字。读不了文件时，用上次解析留下的字。"""

    text_limit, sheet_limit, sheet_rows = _limits(flow["parse"])
    limit = _body_limit(row, flow["parse"])
    draft_rel = ready_draft_rel(row)
    if draft_rel:
        try:
            draft = abs_path(row.library_id, draft_rel).read_bytes()
        except (ValueError, OSError):
            draft = b""
        if draft:
            stats: dict = {}
            raw_text = extract_search_text(
                "整理稿.docx",
                draft,
                collapse=False,
                text_limit=READY_TEXT_LIMIT,
                sheet_limit=sheet_limit,
                sheet_rows=sheet_rows,
                mode=str(flow.get("parse") or "standard"),
                hint=str(flow.get("parse_hint") or ""),
                stats=stats,
            )
            row.original_chars = int(stats.get("original") or 0)
            return raw_text, limit, sheet_rows, draft
    try:
        data = abs_path(row.library_id, row.rel_path).read_bytes()
    except (ValueError, OSError):
        saved = _saved_parsed(row)
        return saved, limit, sheet_rows, None
    stats: dict = {}
    raw_text = extract_search_text(
        row.file_name,
        data,
        collapse=False,
        text_limit=text_limit,
        sheet_limit=sheet_limit,
        sheet_rows=sheet_rows,
        mode=str(flow.get("parse") or "standard"),
        hint=str(flow.get("parse_hint") or ""),
        stats=stats,
    )
    row.original_chars = int(stats.get("original") or 0)
    return raw_text, limit, sheet_rows, data


def _saved_parsed(row: KbDocument) -> str:
    import json

    raw = (row.extra or "").strip()
    if not raw:
        return ""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return ""
    if not isinstance(data, dict):
        return ""
    return str(data.get("parsed_text") or "")


def _limits(parse: str) -> tuple[int, int, int]:
    if parse == "head":
        return _HEAD_TEXT, _HEAD_SHEET, _HEAD_ROWS
    return 20000, 40000, 500


def _body_limit(row: KbDocument, parse: str) -> int:
    """带整理稿的正文最多 10 万字。其它资料仍按原来的上限。"""

    text_limit, sheet_limit, _rows = _limits(parse)
    if is_sheet_name(row.file_name):
        return sheet_limit
    if ready_draft_rel(row):
        return READY_TEXT_LIMIT
    return text_limit


def _notes(db: Session, row: KbDocument) -> list[str]:
    notes: list[str] = []
    for item in list_doc_assets(db, row.id):
        if item.alt_text:
            notes.append(item.alt_text)
        extra = ocr_for_search(item.ocr_text or "")
        if extra:
            notes.append(extra)
    return notes


def _cut(text: str, flow: dict, limit: int) -> list[str]:
    kind = flow["chunk"]
    # 按段落、整篇不看段数上限。按字数时，0 表示切完，正数才停。
    if kind == "paragraph":
        return split_paragraphs(text, 0)
    if kind == "whole":
        return split_whole(text, limit)
    cap = int(flow.get("max_chunks") or 0)
    return split_document_chunks(
        text,
        size=flow["chunk_size"],
        overlap=flow["chunk_overlap"],
        limit=cap,
        collapse=False,
    )
