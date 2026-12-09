"""从资料里抽图并落盘。识图默认关，这刀只抽图、给出处。"""

from __future__ import annotations

import io
import json
import re
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.ai import chat_complete, llm_public
from app.kb.models import KbAsset, KbDocument
from app.kb.pipeline import search_text_for_index
from app.kb.retrieval_index import sync_document_fts
from app.kb.search import alias_needles
from app.kb.store import abs_path, kind_of, remove_file, write_bytes

# 这句是不是在要看图或原件。只决定跑不跑选图，不决定选哪张。
_IMAGE_INTENT = re.compile(
    r"(?:"
    r"图片|配图|截图|扫描件|照片|附图|图文|有图|原件|原图|"
    r"看看.{0,8}(?:图|照|件|证)|"
    r"(?:给|发|传|看|出|列|要|拿).{0,10}(?:图|照|扫描|原件|证件|证照|证书|执照)|"
    r"(?:证件|证照|证书|执照|扫描件).{0,8}(?:图|原件|看看|给我)|"
    r"那张|这张|刚才那"
    r")",
    re.I,
)
_MEANING_SKIP = {
    "什么",
    "多少",
    "哪个",
    "哪些",
    "怎么",
    "如何",
    "一下",
    "这个",
    "那个",
    "还有",
    "以及",
    "请问",
    "可以",
    "是否",
    "有没有",
    "看看",
    "给我",
    "出来",
    "相关",
    "资料",
    "文件",
    "图片",
    "原件",
    "扫描件",
    "证书",
    "证件",
    "证照",
    "认证",
    "执照",
    "证明",
}

_NOTE_INTENT = re.compile(
    r"有没有|有无|是否有|有吗|多少|几张|几份|几本|编号|有效期|证书|证件|证照|认证|执照"
)

OCR_SKIP = "-"

_MIN_SIDE = 80


def _extra(row: KbDocument) -> dict:
    raw = (row.extra or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _set_extra(row: KbDocument, key: str, value) -> None:
    data = _extra(row)
    data[key] = value
    row.extra = json.dumps(data, ensure_ascii=False)


def ready_draft_rel(row: KbDocument) -> str:
    """整理稿导入时另存的稿子。旧资料没有这份。"""

    return str(_extra(row).get("ready_draft") or "")


def remember_ready_draft(row: KbDocument, rel_path: str) -> None:
    """记下整理稿路径。打开原件仍用原来的文件。"""

    _set_extra(row, "ready_draft", rel_path)


def asset_figure_no(item) -> int:
    """图号。没有图号时用抽出顺序。"""

    found = _FIG_NO.findall(getattr(item, "alt_text", "") or "")
    if found:
        return int(found[-1])
    return int(getattr(item, "sort_order", 0) or 0)


def image_groups(row: KbDocument) -> list[dict]:
    """拿资料用的人工分组。旧资料没有。"""

    raw = _extra(row).get("image_groups") or []
    if not isinstance(raw, list):
        return []
    groups: list[dict] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        try:
            start = int(item.get("start") or 0)
            end = int(item.get("end") or 0)
        except (TypeError, ValueError):
            continue
        if start < 1 or end < start:
            continue
        groups.append({"name": str(item.get("name") or "").strip()[:40], "start": start, "end": end})
    return groups


def save_image_groups(row: KbDocument, groups: list[dict]) -> None:
    """整份替换人工分组。只给拿资料用。"""

    _set_extra(row, "image_groups", groups)


def already_extracted(row: KbDocument) -> bool:
    """这份资料是不是已经抽过图。提问前用来跳过读盘。"""

    return bool(_extra(row).get("assets_done"))


def _usable_image(data: bytes) -> bytes | None:
    """太小的图标丢掉。能开就转成 jpeg，打不开但像图片就原样留下。"""

    if not data or len(data) < 80:
        return None
    try:
        from PIL import Image

        image = Image.open(io.BytesIO(data))
        image = image.convert("RGB")
        if min(image.size) < _MIN_SIDE:
            return None
        buf = io.BytesIO()
        image.save(buf, format="JPEG", quality=82)
        return buf.getvalue()
    except Exception:
        return data if len(data) > 800 else None


def _from_pdf(data: bytes) -> list[tuple[int, bytes]]:
    """一页画成一张整页图。不把页里的章、标志和碎图拆开。"""

    try:
        import pypdfium2 as pdfium
    except ImportError:
        return []
    found: list[tuple[int, bytes]] = []
    try:
        doc = pdfium.PdfDocument(data)
    except Exception:
        return []
    try:
        for index in range(len(doc)):
            page = doc[index]
            try:
                image = page.render(scale=2).to_pil().convert("RGB")
                buf = io.BytesIO()
                image.save(buf, format="JPEG", quality=82)
                blob = buf.getvalue()
                if len(blob) > 80:
                    found.append((index + 1, blob))
            except Exception:
                continue
            finally:
                page.close()
    finally:
        doc.close()
    return found


def _from_docx(data: bytes) -> list[tuple[int, bytes]]:
    """按正文里先出现的图来抽。正文没提到的图补在最后。"""

    found: list[tuple[int, bytes]] = []
    for _anchor, raw in docx_figure_sources(data):
        usable = _usable_image(raw)
        if usable:
            found.append((0, usable))
    return found


def docx_figure_sources(data: bytes) -> list[tuple[object, bytes]]:
    """按抽图的同一顺序给出原图。前一项是所在段落，空表示补在文末。"""

    try:
        from docx import Document
    except ImportError:
        return []
    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        return []
    return figures_in_document(doc)


def figures_in_document(doc) -> list[tuple[object, bytes]]:
    """从已经打开的 Word 里按同样顺序取图，段落属于这份文档。"""

    from docx.oxml.ns import qn

    found: list[tuple[object, bytes]] = []
    seen: set[str] = set()

    def take(rid: str | None, anchor) -> None:
        if not rid or rid in seen:
            return
        seen.add(rid)
        part = doc.part.related_parts.get(rid)
        raw = getattr(part, "blob", b"") if part is not None else b""
        if _usable_image(raw):
            found.append((anchor, raw))

    for blip in doc.element.body.iter(qn("a:blip")):
        take(blip.get(qn("r:embed")) or blip.get(qn("r:link")), _figure_anchor(blip))
    for rel in doc.part.rels.values():
        try:
            if "image" not in str(getattr(rel, "reltype", "")):
                continue
            rid = getattr(rel, "rId", None)
        except Exception:
            continue
        take(rid, None)
    return found


def _figure_anchor(node):
    """图所在的正文段落。在文本框里的图不往框里写字。"""

    from docx.oxml.ns import qn

    anchor = None
    current = node
    while current is not None:
        if current.tag == qn("w:txbxContent"):
            return None
        if current.tag == qn("w:p") and anchor is None:
            anchor = current
        current = current.getparent()
    return anchor


def extract_images(file_name: str, data: bytes) -> list[tuple[int, bytes]]:
    """按后缀抽图。独立图片返回一张；抽不到返回空。"""

    suffix = Path(file_name or "").suffix.lower()
    kind = kind_of(file_name)
    if kind == "image":
        usable = _usable_image(data)
        return [(0, usable)] if usable else []
    if suffix == ".pdf":
        return _from_pdf(data)
    if suffix == ".docx":
        return _from_docx(data)
    return []


def clear_assets(db: Session, row: KbDocument) -> None:
    """删图记录。抽出来的另存文件也删；和原件同一路径的不在这里删原件。"""

    items = db.scalars(select(KbAsset).where(KbAsset.document_id == row.id)).all()
    main = (row.rel_path or "").replace("\\", "/")
    for item in items:
        rel = (item.rel_path or "").replace("\\", "/")
        if rel and rel != main:
            remove_file(row.library_id, rel)
    db.execute(KbAsset.__table__.delete().where(KbAsset.document_id == row.id))


def save_extracted_images(db: Session, row: KbDocument, data: bytes) -> list[str]:
    """抽图落盘。已抽过的只补后面缺的，已有的图和识图文字不动。"""

    existing = list(
        db.scalars(
            select(KbAsset).where(KbAsset.document_id == row.id).order_by(KbAsset.sort_order.asc(), KbAsset.id.asc())
        ).all()
    )
    alts = [item.alt_text for item in existing if item.alt_text]
    kind = row.kind or kind_of(row.file_name)
    if kind == "image" and row.rel_path:
        if not existing:
            alt = row.title or row.file_name or "图片"
            db.add(
                KbAsset(
                    library_id=row.library_id,
                    document_id=row.id,
                    rel_path=row.rel_path,
                    page=0,
                    sort_order=0,
                    alt_text=alt,
                )
            )
            alts.append(alt)
        _set_extra(row, "assets_done", True)
        return alts

    pictures = extract_images(row.file_name, data)
    start = len(existing)
    if start >= len(pictures):
        _set_extra(row, "assets_done", True)
        return alts
    for offset, (page, blob) in enumerate(pictures[start:]):
        index = start + offset + 1
        alt = f"第{page}页图{index}" if page else f"图{index}"
        rel = f"assets/{row.id}/{index:02d}.jpg"
        write_bytes(row.library_id, rel, blob)
        db.add(
            KbAsset(
                library_id=row.library_id,
                document_id=row.id,
                rel_path=rel,
                page=page,
                sort_order=index,
                alt_text=alt,
            )
        )
        alts.append(alt)
    _set_extra(row, "assets_done", True)
    return alts


def append_asset_alts(row: KbDocument, alts: list[str], limit: int = 20000) -> None:
    """图名写进检索正文，没识图也能按「第几页图」搜到。"""

    extra = " ".join(item for item in alts if item and item not in (row.search_text or ""))
    if not extra:
        return
    row.search_text = ((row.search_text or "") + " " + extra).strip()[:limit]


def align_ready_figure_names(db: Session, row: KbDocument, data: bytes) -> None:
    """整理稿的图号按正文出现顺序。对不上就保持抽出时的名字。"""

    if Path(row.file_name or "").suffix.lower() != ".docx":
        return
    assets = list_doc_assets(db, row.id)
    _rel_blobs, body_blobs = _docx_image_bytes(data)
    if not assets or len(body_blobs) != len(assets):
        return
    saved: list[bytes] = []
    for item in assets:
        try:
            saved.append(abs_path(row.library_id, item.rel_path).read_bytes())
        except (ValueError, OSError):
            return
    order = _same_images(saved, body_blobs)
    if order is None:
        return
    for reading_index, asset_index in enumerate(order, start=1):
        assets[asset_index].alt_text = f"图{reading_index}"
        assets[asset_index].sort_order = reading_index


def attach_ready_figure_text(db: Session, row: KbDocument, text: str) -> None:
    """把整理稿里以「图N」开头的段落抄到同号的图上。不识图。"""

    grouped = _ready_figure_lines(text)
    if not grouped:
        return
    for item in list_doc_assets(db, row.id):
        if (item.ocr_text or "").strip():
            continue
        number = next((num for num in _figure_nos(item.alt_text or "") if num in grouped), "")
        if not number:
            continue
        pieces = [piece for piece in grouped[number] if piece] or ["无单独文字"]
        caption = pieces[0][:200]
        words = "\n".join(pieces)[:1500]
        item.ocr_text = pack_asset_note(caption, "", words)


def _ready_figure_lines(text: str) -> dict[str, list[str]]:
    """只认单独成段、开头是图号的句子。"""

    grouped: dict[str, list[str]] = {}
    for line in (text or "").splitlines():
        match = re.match(r"^图\s*(\d+)\s*(.*)$", line.strip())
        if not match:
            continue
        words = match.group(2).strip()
        grouped.setdefault(match.group(1), []).append(words)
    return grouped


def _docx_image_bytes(data: bytes) -> tuple[list[bytes], list[bytes]]:
    """同一份 Word 的两份图：抽出顺序，以及正文里出现的顺序。"""

    try:
        from docx import Document
        from docx.oxml.ns import qn
    except ImportError:
        return [], []
    try:
        doc = Document(io.BytesIO(data))
    except Exception:
        return [], []
    rel_blobs: list[bytes] = []
    for rel in doc.part.rels.values():
        try:
            if "image" not in str(getattr(rel, "reltype", "")):
                continue
            usable = _usable_image(rel.target_part.blob)
        except Exception:
            continue
        if usable:
            rel_blobs.append(usable)
    body_blobs: list[bytes] = []
    seen: set[str] = set()
    for blip in doc.element.body.iter(qn("a:blip")):
        rid = blip.get(qn("r:embed")) or blip.get(qn("r:link"))
        if not rid or rid in seen:
            continue
        seen.add(rid)
        part = doc.part.related_parts.get(rid)
        if part is None:
            continue
        usable = _usable_image(getattr(part, "blob", b""))
        if usable:
            body_blobs.append(usable)
    return rel_blobs, body_blobs


def _same_images(rel_blobs: list[bytes], body_blobs: list[bytes]) -> list[int] | None:
    """正文顺序里的每一张，对应抽出列表的第几张。有对不上的就放弃。"""

    import hashlib

    rel_hash = [hashlib.sha256(blob).hexdigest() for blob in rel_blobs]
    used: set[int] = set()
    order: list[int] = []
    for blob in body_blobs:
        digest = hashlib.sha256(blob).hexdigest()
        found = next((index for index, item in enumerate(rel_hash) if index not in used and item == digest), None)
        if found is None:
            return None
        used.add(found)
        order.append(found)
    if len(order) != len(rel_blobs):
        return None
    return order


def _asset_caption(item: KbAsset, limit: int = 240) -> str:
    """给选图模型看的一小段：图名 + 识图文字。"""

    name = (item.alt_text or "").strip()
    text = re.sub(r"\s+", " ", ocr_for_search(item.ocr_text or "")).strip()
    if len(text) > limit:
        text = text[:limit]
    return f"{name} {text}".strip()


def _parse_picked_ids(text: str, allowed: set[int]) -> list[int]:
    """只收下模型点名的图编号，别的数字丢掉。"""

    raw = (text or "").strip()
    if not raw or raw in {"无", "没有", "none", "[]"}:
        return []
    found: list[int] = []
    for match in re.findall(r"A(\d+)", raw, flags=re.I):
        num = int(match)
        if num in allowed and num not in found:
            found.append(num)
    if found:
        return found
    for match in re.findall(r"\d+", raw):
        num = int(match)
        if num in allowed and num not in found:
            found.append(num)
    return found


def user_wants_images(question: str) -> bool:
    """这句是不是在要看图或原件。长粘贴不当成要图。"""

    text = (question or "").strip()
    if not text:
        return False
    if len(text) > 160:
        return bool(re.search(r"(?:看看|给我|出示|打开).{0,8}(?:图|照|原件)|把图|配图|有图吗", text, re.I))
    return bool(_IMAGE_INTENT.search(text))


def _meaning_terms(question: str) -> list[str]:
    """问句里用来对图意的词，不用二字切片。"""

    found = re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2,}", question.strip().lower())
    terms: list[str] = []
    for token in found:
        if token in _MEANING_SKIP:
            continue
        if token not in terms:
            terms.append(token)
        if len(token) >= 4:
            for index in range(0, len(token) - 3):
                piece = token[index : index + 4]
                if piece not in _MEANING_SKIP and piece not in terms:
                    terms.append(piece)
    long_terms = [item for item in terms if len(item) >= 3]
    abbrev = [item for item in terms if re.fullmatch(r"[a-z]*\d+[a-z0-9]*", item)]
    return long_terms or abbrev or [item for item in terms if len(item) >= 2]


def match_assets_by_meaning(question: str, items: list[KbAsset], aliases: list | None = None) -> list[KbAsset]:
    """问句和图意、关键词对得上的都留下。库里配置的叫法也能对上。"""

    terms = list(_meaning_terms(question))
    for item in alias_needles(question, aliases):
        if item not in terms:
            terms.append(item)
    if not terms:
        return []
    picked: list[KbAsset] = []
    for item in items:
        parts = parse_asset_note(ocr_for_search(item.ocr_text or ""))
        head = f"{item.alt_text or ''} {parts['caption']} {parts['keywords']}".lower()
        words = (parts["words"] or "").lower()
        if any(term in head for term in terms):
            picked.append(item)
            continue
        # 旧数据没有图意时，较长的全称对图上的字
        if any(len(term) >= 4 and term in words for term in terms):
            picked.append(item)
    return picked


def need_asset_notes(question: str) -> bool:
    """问有没有、多少张、编号时，也要用图上的字。不一定出图。"""

    text = (question or "").strip()
    if not text:
        return False
    if user_wants_images(text):
        return True
    return bool(_NOTE_INTENT.search(text))


def pick_assets_for_notes(question: str, items: list[KbAsset], aliases: list | None = None) -> list[KbAsset]:
    """给回答当原文的图上说明。只做字面对上，不再打一轮选图。"""

    if not need_asset_notes(question) or not items:
        return []
    return match_assets_by_meaning(question, items, aliases)


def _pick_assets_by_llm(question: str, items: list[KbAsset]) -> list[KbAsset]:
    """字面对不上时再让模型挑。失败当这次没图，不拖死回答。"""

    if not llm_public().get("has_key"):
        return []
    by_id = {item.id: item for item in items if item.id}
    if not by_id:
        return []
    lines = []
    for item in items:
        if not item.id:
            continue
        caption = _asset_caption(item)
        if not caption:
            continue
        lines.append(f"[A{item.id}] {caption}")
    if not lines:
        return []
    prompt = (
        "用户确实在要图。按意思选真正符合的图。标题不必一字不差。\n"
        "用户可能要好几样。有一样选一样，缺的不要拿别的证件凑。\n"
        "只是碰巧出现了相近的字、但不是同一类东西，不要选。\n"
        "不确定就不要选。\n"
        "只输出符合的编号，例如：A11,A4\n"
        "一个都没有就输出：无\n"
        "不要解释。\n\n"
        f"用户问题：{question}\n\n"
        + "\n".join(lines)
    )
    try:
        answer = chat_complete(
            [
                {"role": "system", "content": "你只选图，不回答问题本身。"},
                {"role": "user", "content": prompt},
            ],
            timeout=60,
        )
    except Exception:
        return []
    picked = []
    for asset_id in _parse_picked_ids(answer, set(by_id)):
        picked.append(by_id[asset_id])
    return picked


def pick_assets_when_unsplit(question: str, items: list[KbAsset]) -> list[KbAsset]:
    """拿资料分不出页时，让模型按意思挑。页太多就不喊，也不要把整份交出去。"""

    if len(items) > 40 or not any(getattr(item, "id", None) for item in items):
        return []
    return _pick_assets_by_llm(question, items)


def pick_assets_by_meaning(question: str, items: list[KbAsset], aliases: list | None = None) -> list[KbAsset]:
    """没要图就不跑选图。对得上的直接带；对不上再问模型，失败就不带图。"""

    q = question.strip()
    if not q or not items:
        return []
    if not user_wants_images(q):
        return []
    matched = match_assets_by_meaning(q, items, aliases)
    if matched:
        return matched
    return _pick_assets_by_llm(q, items)


def asset_notes_for_ask(items: list[KbAsset], limit: int = 500) -> str:
    """命中图的图意和字，给回答当原文。"""

    lines = []
    for item in items:
        text = ocr_for_search(item.ocr_text or "")
        if not text:
            continue
        if len(text) > limit:
            text = text[:limit]
        name = (item.alt_text or "图").strip()
        lines.append(f"【{name}】{text}")
    return "\n".join(lines)


def _group_assets(doc_ids: list[int], chosen: list[KbAsset]) -> dict[int, list[KbAsset]]:
    picked = {doc_id: [] for doc_id in doc_ids}
    for item in chosen:
        picked.setdefault(item.document_id, []).append(item)
    return picked


def assets_for_ask(
    db: Session,
    doc_ids: list[int],
    question: str = "",
    aliases: list | None = None,
) -> tuple[dict[int, list[KbAsset]], dict[int, list[KbAsset]]]:
    """说明用图、展示用图分开。没认过字的不带。"""

    if not doc_ids:
        return {}, {}
    rows = db.scalars(
        select(KbAsset).where(KbAsset.document_id.in_(doc_ids)).order_by(KbAsset.sort_order.asc(), KbAsset.id.asc())
    ).all()
    candidates = [item for item in rows if ocr_for_search(item.ocr_text or "")]
    notes = _group_assets(doc_ids, pick_assets_for_notes(question, candidates, aliases))
    shown = _group_assets(doc_ids, pick_assets_by_meaning(question, candidates, aliases))
    return notes, shown


_FIG_NO = re.compile(r"图\s*(\d+)")
# 回答里的「图5至图9」「图5到图9」。两边都要有图号，避免把普通数字连进去。
_FIG_SPAN = re.compile(r"图\s*(\d+)\s*[至到]\s*图\s*(\d+)")


def _figure_nos(text: str) -> set[str]:
    """抽出完整图号，避免「图1」误配进「图10」。"""

    return set(_FIG_NO.findall(text or ""))


def _cited_figure_order(answer: str) -> dict[str, tuple[int, int]]:
    """回答里点到的图号，以及它们的先后。

    「图5至图9」会把中间的号也算上，排在起点后面、按数字从小到大。
    起点不小于终点时不展开，只保留写出来的那两个号。
    """

    order: dict[str, tuple[int, int]] = {}
    for index, num in enumerate(_FIG_NO.findall(answer or "")):
        order.setdefault(num, (index, int(num)))
    for match in _FIG_SPAN.finditer(answer or ""):
        start, end = int(match.group(1)), int(match.group(2))
        if start >= end:
            continue
        place = order.get(str(start), (match.start(), start))[0]
        for number in range(start, end + 1):
            order[str(number)] = (place, number)
    return order


def pick_assets_cited_in_answer(items: list[KbAsset], answer: str, limit: int = 8) -> list[KbAsset]:
    """只留回答里写到的图。写了「至」或「到」时，中间已经有的图号也算。"""

    order = _cited_figure_order(answer)
    if not order or not items:
        return []
    cited = set(order)
    picked: list[KbAsset] = []
    seen: set[int] = set()
    ranked = sorted(
        items,
        key=lambda item: min((order.get(num, (99, 99)) for num in _figure_nos(item.alt_text or "")), default=(99, 99)),
    )
    for item in ranked:
        if item.id in seen:
            continue
        if not (_figure_nos(item.alt_text or "") & cited):
            continue
        seen.add(item.id)
        picked.append(item)
        if len(picked) >= limit:
            break
    return picked


def assets_for_docs(db: Session, doc_ids: list[int], question: str = "") -> dict[int, list[KbAsset]]:
    """只要展示用的图。"""

    _notes, shown = assets_for_ask(db, doc_ids, question)
    return shown


def asset_dict(row: KbAsset) -> dict:
    return {
        "id": row.id,
        "alt": row.alt_text or "",
        "page": row.page or 0,
        "url": f"/api/v1/kb/assets/{row.id}/file",
    }


def document_images_pdf(db: Session, row: KbDocument, asset_ids: list[int] | None = None) -> bytes | None:
    """把这份资料抽出的图按原顺序合成一个 PDF。

    asset_ids 有值时只收这些图，而且必须是这份资料自己的。没有能打开的图就返回空。
    """

    from PIL import Image

    wanted = {int(item) for item in asset_ids} if asset_ids else None
    pages: list = []
    try:
        for item in list_doc_assets(db, row.id):
            if wanted is not None and item.id not in wanted:
                continue
            image = None
            try:
                image = Image.open(abs_path(row.library_id, item.rel_path))
                image.thumbnail((1600, 2200))
                if image.mode != "RGB":
                    rgb = image.convert("RGB")
                    image.close()
                    image = rgb
                pages.append(image)
                image = None
            except (ValueError, OSError, Exception):
                if image is not None:
                    image.close()
                continue
        if not pages:
            return None
        buf = io.BytesIO()
        pages[0].save(buf, format="PDF", save_all=True, append_images=pages[1:])
        return buf.getvalue()
    finally:
        for image in pages:
            image.close()


def parse_asset_note(text: str) -> dict[str, str]:
    """把存着的一段拆成图意、关键词、图上的字。旧数据整段落到字。"""

    value = (text or "").strip()
    empty = {"caption": "", "keywords": "", "words": ""}
    if not value or value == OCR_SKIP:
        return empty
    caption_m = re.search(r"图意[：:]\s*(.*?)(?=\n关键词[：:]|\n图上的字[：:]|$)", value, flags=re.S)
    keyword_m = re.search(r"关键词[：:]\s*(.*?)(?=\n图意[：:]|\n图上的字[：:]|$)", value, flags=re.S)
    words_m = re.search(r"图上的字[：:]\s*(.*)\Z", value, flags=re.S)
    if not (caption_m or keyword_m or words_m):
        return {"caption": "", "keywords": "", "words": value}
    words = (words_m.group(1) if words_m else "").strip()
    if words in {"无", "没有"}:
        words = ""
    return {
        "caption": (caption_m.group(1) if caption_m else "").strip()[:200],
        "keywords": re.sub(r"\s+", " ", (keyword_m.group(1) if keyword_m else "").strip())[:200],
        "words": words[:1500],
    }


def pack_asset_note(caption: str, keywords: str, words: str) -> str:
    """三块写回一段，检索和提问仍读这一段。"""

    cap = (caption or "").strip()
    keys = (keywords or "").strip()
    body = (words or "").strip()
    if body in {"无", "没有"}:
        body = ""
    if not cap and not keys and not body:
        return ""
    lines = []
    if cap:
        lines.append(f"图意：{cap}")
    if keys:
        lines.append(f"关键词：{keys}")
    lines.append(f"图上的字：{body or '无'}")
    return "\n".join(lines)


def normalize_asset_note(text: str) -> str:
    """识图结果整理成统一三段。"""

    parts = parse_asset_note(text)
    return pack_asset_note(parts["caption"], parts["keywords"], parts["words"])


def ocr_for_search(text: str) -> str:
    """空的或失败标记不进检索。"""

    value = (text or "").strip()
    if not value or value == OCR_SKIP:
        return ""
    return value


def ocr_for_edit(text: str) -> str:
    """给预览改字用。失败标记显示成空。"""

    return ocr_for_search(text)


def asset_edit_dict(row: KbAsset) -> dict:
    data = asset_dict(row)
    parts = parse_asset_note(ocr_for_edit(row.ocr_text or ""))
    data["caption"] = parts["caption"]
    data["keywords"] = parts["keywords"]
    data["ocr_text"] = parts["words"]
    return data


def list_doc_assets(db: Session, document_id: int) -> list[KbAsset]:
    return list(
        db.scalars(
            select(KbAsset).where(KbAsset.document_id == document_id).order_by(KbAsset.sort_order.asc(), KbAsset.id.asc())
        ).all()
    )


def rebuild_search_text(db: Session, row: KbDocument) -> None:
    """按已保存的清洗正文 + 图名 + 识图文字重拼检索正文。

    旧资料没有 clean_text 时保持 search_text 原样，避免把图名重复追加一遍，
    也避免改动内容戳触发全库重嵌入。要迁移旧资料，走一次解析/清洗。
    """

    base = (row.clean_text or "").strip()
    assets = list_doc_assets(db, row.id)
    if not base:
        # 旧资料没有 clean_text：先把已知的图名和识图文字从原正文里拿掉，再按当前图重拼。
        legacy = row.search_text or ""
        for item in assets:
            if item.alt_text:
                legacy = legacy.replace(item.alt_text, " ")
            extra = ocr_for_search(item.ocr_text or "")
            if extra:
                legacy = legacy.replace(extra, " ")
        base = " ".join(legacy.split())
    if not base and not assets:
        return
    parts = [base] if base else []
    for item in assets:
        if item.alt_text:
            parts.append(item.alt_text)
        extra = ocr_for_search(item.ocr_text or "")
        if extra:
            parts.append(extra)
    # 正文和图上的字都留下，不再按 2 万字截断
    row.search_text = " ".join(part for part in parts if part).strip()
    sync_document_fts(db, row)
