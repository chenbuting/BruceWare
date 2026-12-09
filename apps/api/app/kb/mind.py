"""深度目录：把资料编译成实体、事件、关系、证据。提问只走这张图，不走原来的检索。"""

from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path
from typing import Any

from sqlalchemy import delete, or_, select
from sqlalchemy.orm import Session

from app.core.ai import _post, chat_complete, llm_public, load_llm
from app.kb.models import KbAsset, KbDocument, KbLibrary, KbMindEdge, KbMindEvidence, KbMindMedia, KbMindNode
from app.kb.policy import parse_policy
from app.kb.store import abs_path

_PASSAGE = 1400
# 外面的工具写入时用这个标记。整理时留着，但不算「这段已经由本项目的模型抽过」。
_TOOL_PASSAGE = "tool"
_PASSAGES = 6
_TEXT_CAP = 9000
_MEDIA = {".mp3", ".wav", ".m4a", ".mp4", ".webm", ".mpeg", ".mpga", ".ogg", ".flac"}
_MEDIA_BYTES = 20 * 1024 * 1024
_PDF_BYTES = 30 * 1024 * 1024


def quote_supported(quote: str, source: str) -> bool:
    """原句必须能在给定正文里找到，才允许收下。"""

    text = re.sub(r"\s+", "", quote or "")
    hay = re.sub(r"\s+", "", source or "")
    return bool(text) and text in hay


def parse_mind_payload(raw: str) -> dict[str, list]:
    """从模型回复里取出 JSON。解析失败就当没抽出。"""

    text = (raw or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return {"entities": [], "events": [], "relations": [], "aliases": []}
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return {"entities": [], "events": [], "relations": [], "aliases": []}
    if not isinstance(data, dict):
        return {"entities": [], "events": [], "relations": [], "aliases": []}
    return {
        "entities": _dicts(data.get("entities")),
        "events": _dicts(data.get("events")),
        "relations": _dicts(data.get("relations")),
        "aliases": _dicts(data.get("aliases")),
    }


def _dicts(raw: Any) -> list[dict]:
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def mind_multimodal_enabled(row: KbLibrary) -> bool:
    """这个库有没有勾选原生多模态。没写过就是关。"""

    return bool(_extra_data(row).get("mind_multimodal"))


def _extra_data(row: KbLibrary) -> dict:
    """读库上的附加记录。坏了就当空，不碰别的字段。"""

    try:
        data = json.loads(row.extra or "{}")
    except json.JSONDecodeError:
        data = {}
    return data if isinstance(data, dict) else {}


def set_mind_multimodal(row: KbLibrary, enabled: bool) -> None:
    """只改深度目录的开关，不改库里其他附加记录。"""

    data = _extra_data(row)
    data["mind_multimodal"] = bool(enabled)
    row.extra = json.dumps(data, ensure_ascii=False)


def _limit_number(value: object, default: int, low: int, high: int) -> int:
    """把页面填的数字收进允许的范围。填错就用默认。"""

    try:
        number = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        number = default
    return min(high, max(low, number))


def mind_limits(row: KbLibrary) -> dict[str, int]:
    """这个库的深度提问范围。没改过就用原来的默认。"""

    data = _extra_data(row)
    return {
        "hops": _limit_number(data.get("mind_hops"), 3, 1, 8),
        "starts": _limit_number(data.get("mind_starts"), 8, 1, 30),
        # 叫 node_cap，不能叫 nodes。nodes 是图谱上的点，同名会把点名单盖掉。
        "node_cap": _limit_number(data.get("mind_nodes"), 40, 1, 200),
        "name_len": _limit_number(data.get("mind_name_len"), 2, 1, 6),
    }


def set_mind_limits(
    row: KbLibrary,
    hops: int | None = None,
    starts: int | None = None,
    node_cap: int | None = None,
    name_len: int | None = None,
) -> None:
    """只改填了的那几项，其它附加记录不动。"""

    data = _extra_data(row)
    if hops is not None:
        data["mind_hops"] = _limit_number(hops, 3, 1, 8)
    if starts is not None:
        data["mind_starts"] = _limit_number(starts, 8, 1, 30)
    if node_cap is not None:
        data["mind_nodes"] = _limit_number(node_cap, 40, 1, 200)
    if name_len is not None:
        data["mind_name_len"] = _limit_number(name_len, 2, 1, 6)
    row.extra = json.dumps(data, ensure_ascii=False)


def mind_hops(row: KbLibrary) -> int:
    """沿关系再走几步。"""

    return mind_limits(row)["hops"]


def set_mind_hops(row: KbLibrary, hops: int) -> None:
    """记下这个库要走的步数。"""

    set_mind_limits(row, hops=hops)


def document_source(db: Session, row: KbDocument, multimodal: bool, full: bool = False) -> str:
    """深度目录要读的字。不写回左边的正文和切片。

    full 为真时不截断，给外部写入核对后面的原句。页面上的整理仍只用截断后的正文。
    """

    parts: list[str] = []
    body = (row.clean_text or row.search_text or "").strip()
    if multimodal and _is_pdf(row):
        layout = _pdf_layout_for(row)
        if layout:
            body = layout
    if body:
        parts.append(body)
    assets = db.scalars(select(KbAsset).where(KbAsset.document_id == row.id)).all()
    for asset in assets:
        ocr = (asset.ocr_text or "").strip()
        if not ocr:
            continue
        label = asset.alt_text or "图"
        parts.append(f"[{label}]\n{ocr}")
    if multimodal and (row.sheet_json or "").strip():
        parts.append(str(row.sheet_json)[:4000])
    text = "\n\n".join(parts)
    if full:
        return text
    return text[:_TEXT_CAP]


def _passages(text: str) -> list[str]:
    """按段切开给模型看。切太长的只留前几段。"""

    chunks: list[str] = []
    buf = ""
    for block in re.split(r"\n\s*\n", text):
        block = block.strip()
        if not block:
            continue
        if len(buf) + len(block) > _PASSAGE and buf:
            chunks.append(buf)
            buf = block
        else:
            buf = f"{buf}\n{block}".strip()
        if len(chunks) >= _PASSAGES:
            break
    if buf and len(chunks) < _PASSAGES:
        chunks.append(buf)
    return chunks


def _prompt(passage: str, known: list[str]) -> list[dict[str, str]]:
    names = "、".join(known[:40]) or "（还没有）"
    return [
        {
            "role": "system",
            "content": (
                "你在把一段资料收成图谱。按语义理解指代和别称，关系没写明也可以推断。"
                "和已有名字是同一个对象时，写进 aliases，不要另起一个点。"
                "每条都必须带上这段正文里真实存在的一句原文。正文里没有依据的不要写。"
                "只返回 JSON，不要解释。"
            ),
        },
        {
            "role": "user",
            "content": (
                f"已有名字：{names}\n"
                "JSON 格式："
                '{"entities":[{"name":"","quote":""}],'
                '"events":[{"name":"","quote":""}],'
                '"relations":[{"src":"","dst":"","relation":"","quote":"","inferred":false}],'
                '"aliases":[{"name":"","same_as":"","quote":""}]}\n'
                f"正文：\n{passage}"
            ),
        },
    ]


def plain_name(name: str) -> str:
    """去掉空白后的名字。空格不同仍算同一个。"""

    return re.sub(r"\s+", "", (name or "").strip()).casefold()


def name_groups(aliases: list[dict]) -> list[set[str]]:
    """库里已经写过的简称和全称。没写就是空，不靠固定词表。"""

    groups: list[set[str]] = []
    for item in aliases or []:
        if not isinstance(item, dict):
            continue
        names = {plain_name(str(item.get("word") or ""))}
        names.update(plain_name(str(part)) for part in item.get("means") or [])
        names.discard("")
        if len(names) > 1:
            groups.append(names)
    return groups


def match_existing(name: str, labeled: list[tuple[str, list[str]]], groups: list[set[str]]) -> int | None:
    """名字对上已有点，或库里的简称对照对上了，就返回那个点。否则返回空。"""

    key = plain_name(name)
    if not key:
        return None
    for index, (title, extras) in enumerate(labeled):
        have = {plain_name(title)} | {plain_name(part) for part in extras}
        have.discard("")
        if key in have:
            return index
        for group in groups:
            if key in group and have & group:
                return index
    return None


def _is_pdf(row: KbDocument) -> bool:
    if (row.kind or "") == "pdf":
        return True
    return Path(row.file_name or row.title or "").suffix.lower() == ".pdf"


def pdf_layout_text(data: bytes) -> str:
    """按页读 PDF 版面。读不到就空，不改原来的正文。"""

    try:
        from pypdf import PdfReader
    except ImportError:
        return ""
    try:
        reader = PdfReader(io.BytesIO(data))
    except Exception:
        return ""
    parts: list[str] = []
    for index, page in enumerate(reader.pages[:40], start=1):
        text = ""
        try:
            text = page.extract_text(extraction_mode="layout") or ""
        except Exception:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
        text = text.strip()
        if text:
            parts.append(f"第{index}页\n{text}")
    return "\n\n".join(parts)


def _pdf_layout_for(row: KbDocument) -> str:
    """只在深度目录里重读 PDF 原件。文件太大或打不开就跳过。"""

    try:
        path = abs_path(row.library_id, row.rel_path)
        if not path.is_file() or path.stat().st_size > _PDF_BYTES:
            return ""
        return pdf_layout_text(path.read_bytes())
    except Exception:
        return ""


def _groups_for(db: Session, library_id: int) -> list[set[str]]:
    library = db.get(KbLibrary, library_id)
    if library is None:
        return []
    return name_groups(parse_policy(library).get("aliases") or [])


def _known_labels(db: Session, library_id: int) -> list[str]:
    """已经收过的名字，包括同一个点上的其他叫法。"""

    labels: list[str] = []
    nodes = db.scalars(select(KbMindNode).where(KbMindNode.library_id == library_id)).all()
    for node in nodes:
        labels.append(node.name)
        labels.extend(part.strip() for part in (node.also_names or "").split("\n") if part.strip())
    return labels[:40]


def _remember(node: KbMindNode, *names: str) -> None:
    """把其他叫法记在同一个点上。"""

    have = [node.name]
    have.extend(part.strip() for part in (node.also_names or "").split("\n") if part.strip())
    seen = {plain_name(item) for item in have}
    for name in names:
        label = (name or "").strip()[:200]
        key = plain_name(label)
        if not label or not key or key in seen or len(have) >= 20:
            continue
        have.append(label)
        seen.add(key)
    node.also_names = "\n".join(have[1:])


def _labeled(nodes: list[KbMindNode]) -> list[tuple[str, list[str]]]:
    return [
        (node.name, [part.strip() for part in (node.also_names or "").split("\n") if part.strip()])
        for node in nodes
    ]


def _node(
    db: Session,
    library_id: int,
    kind: str,
    name: str,
    groups: list[set[str]] | None = None,
) -> KbMindNode | None:
    label = (name or "").strip()[:200]
    if not label:
        return None
    nodes = db.scalars(
        select(KbMindNode).where(KbMindNode.library_id == library_id, KbMindNode.kind == kind)
    ).all()
    hit = match_existing(label, _labeled(nodes), groups or [])
    if hit is not None:
        _remember(nodes[hit], label)
        return nodes[hit]
    row = KbMindNode(library_id=library_id, kind=kind, name=label)
    db.add(row)
    db.flush()
    return row


def _merge_nodes(db: Session, keep: KbMindNode, drop: KbMindNode) -> KbMindNode:
    """两个点是同一个对象时合成一个。原句和关系都挪到留下的那个点上。"""

    if keep.id == drop.id:
        return keep
    if drop.id < keep.id:
        keep, drop = drop, keep
    _remember(keep, drop.name, *(part for part in (drop.also_names or "").split("\n")))
    for item in db.scalars(select(KbMindEvidence).where(KbMindEvidence.node_id == drop.id)).all():
        item.node_id = keep.id
    edges = db.scalars(
        select(KbMindEdge).where(or_(KbMindEdge.src_id == drop.id, KbMindEdge.dst_id == drop.id))
    ).all()
    for edge in edges:
        if edge.src_id == drop.id:
            edge.src_id = keep.id
        if edge.dst_id == drop.id:
            edge.dst_id = keep.id
        if edge.src_id == edge.dst_id:
            for item in db.scalars(select(KbMindEvidence).where(KbMindEvidence.edge_id == edge.id)).all():
                item.edge_id = None
                item.node_id = keep.id
            db.delete(edge)
    db.flush()
    seen: dict[tuple[int, int, str], KbMindEdge] = {}
    for edge in db.scalars(select(KbMindEdge).where(KbMindEdge.library_id == keep.library_id)).all():
        key = (edge.src_id, edge.dst_id, edge.relation or "")
        prev = seen.get(key)
        if prev is None:
            seen[key] = edge
            continue
        for item in db.scalars(select(KbMindEvidence).where(KbMindEvidence.edge_id == edge.id)).all():
            item.edge_id = prev.id
        db.delete(edge)
    db.delete(drop)
    db.flush()
    return keep


def passage_stamp(text: str) -> str:
    """一段正文的标记。字没变，标记就不变。"""

    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()[:32]


def _evidence(
    db: Session,
    library_id: int,
    document_id: int,
    quote: str,
    node_id: int | None,
    edge_id: int | None,
    passage_key: str,
) -> None:
    db.add(
        KbMindEvidence(
            library_id=library_id,
            document_id=document_id,
            node_id=node_id,
            edge_id=edge_id,
            quote=(quote or "").strip()[:500],
            passage_key=passage_key[:40],
        )
    )


def _apply_payload(
    db: Session,
    library_id: int,
    document_id: int,
    source: str,
    payload: dict[str, list],
    passage_key: str,
    groups: list[set[str]] | None = None,
) -> int:
    """把对得上原句的条目写进图谱。返回收下的条数。"""

    kept = 0
    known = groups or []
    for item in payload["entities"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        node = _node(db, library_id, "entity", str(item.get("name") or ""), known)
        if node is None:
            continue
        _evidence(db, library_id, document_id, quote, node.id, None, passage_key)
        kept += 1
    for item in payload["events"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        node = _node(db, library_id, "event", str(item.get("name") or ""), known)
        if node is None:
            continue
        _evidence(db, library_id, document_id, quote, node.id, None, passage_key)
        kept += 1
    for item in payload["aliases"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        left = _node(db, library_id, "entity", str(item.get("name") or ""), known)
        right = _node(db, library_id, "entity", str(item.get("same_as") or ""), known)
        if left is None or right is None:
            continue
        if left.id != right.id:
            left = _merge_nodes(db, left, right)
        _evidence(db, library_id, document_id, quote, left.id, None, passage_key)
        kept += 1
    for item in payload["relations"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        src = _node(db, library_id, "entity", str(item.get("src") or ""), known)
        dst = _node(db, library_id, "entity", str(item.get("dst") or ""), known)
        if src is None or dst is None or src.id == dst.id:
            continue
        edge = KbMindEdge(
            library_id=library_id,
            src_id=src.id,
            dst_id=dst.id,
            relation=str(item.get("relation") or "相关")[:80],
            inferred=1 if item.get("inferred") else 0,
        )
        db.add(edge)
        db.flush()
        _evidence(db, library_id, document_id, quote, None, edge.id, passage_key)
        kept += 1
    return kept


def _evidence_held(
    db: Session,
    document_id: int,
    quote: str,
    node_id: int | None,
    edge_id: int | None,
) -> bool:
    """同一份资料、同一句、同一个点或同一条边，已经有过就不再写。"""

    stmt = select(KbMindEvidence.id).where(
        KbMindEvidence.document_id == document_id,
        KbMindEvidence.quote == quote,
    )
    if node_id is not None:
        stmt = stmt.where(KbMindEvidence.node_id == node_id)
    if edge_id is not None:
        stmt = stmt.where(KbMindEvidence.edge_id == edge_id)
    return db.scalar(stmt) is not None


def save_tool_graph(db: Session, document_id: int, payload: dict[str, Any]) -> dict[str, Any]:
    """外面的工具把抽好的关系写进深度目录。不调用本项目设置里的模型。"""

    row = db.get(KbDocument, document_id)
    if row is None:
        return {"ok": False, "error": "没有这份资料"}
    library = db.get(KbLibrary, row.library_id)
    if library is None:
        return {"ok": False, "error": "没有这个库"}
    source = document_source(db, row, mind_multimodal_enabled(library), full=True)
    data = payload if isinstance(payload, dict) else {}
    groups = _groups_for(db, row.library_id)
    kept = 0
    dropped = 0

    def take_node(kind: str, name: str, quote: str) -> None:
        nonlocal kept, dropped
        if not quote_supported(quote, source):
            dropped += 1
            return
        node = _node(db, row.library_id, kind, name, groups)
        if node is None:
            dropped += 1
            return
        text = quote.strip()[:500]
        if _evidence_held(db, row.id, text, node.id, None):
            return
        _evidence(db, row.library_id, row.id, text, node.id, None, _TOOL_PASSAGE)
        kept += 1

    for item in data.get("entities") or []:
        if isinstance(item, dict):
            take_node("entity", str(item.get("name") or ""), str(item.get("quote") or ""))
    for item in data.get("events") or []:
        if isinstance(item, dict):
            take_node("event", str(item.get("name") or ""), str(item.get("quote") or ""))
    for item in data.get("aliases") or []:
        if not isinstance(item, dict):
            continue
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            dropped += 1
            continue
        left = _node(db, row.library_id, "entity", str(item.get("name") or ""), groups)
        right = _node(db, row.library_id, "entity", str(item.get("same_as") or ""), groups)
        if left is None or right is None:
            dropped += 1
            continue
        if left.id != right.id:
            left = _merge_nodes(db, left, right)
        text = quote.strip()[:500]
        if not _evidence_held(db, row.id, text, left.id, None):
            _evidence(db, row.library_id, row.id, text, left.id, None, _TOOL_PASSAGE)
            kept += 1
    for item in data.get("relations") or []:
        if not isinstance(item, dict):
            continue
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            dropped += 1
            continue
        src = _node(db, row.library_id, "entity", str(item.get("src") or ""), groups)
        dst = _node(db, row.library_id, "entity", str(item.get("dst") or ""), groups)
        if src is None or dst is None or src.id == dst.id:
            dropped += 1
            continue
        relation = str(item.get("relation") or "相关")[:80]
        edge = db.scalar(
            select(KbMindEdge).where(
                KbMindEdge.library_id == row.library_id,
                KbMindEdge.src_id == src.id,
                KbMindEdge.dst_id == dst.id,
                KbMindEdge.relation == relation,
            )
        )
        if edge is None:
            edge = KbMindEdge(
                library_id=row.library_id,
                src_id=src.id,
                dst_id=dst.id,
                relation=relation,
                inferred=1 if item.get("inferred") else 0,
            )
            db.add(edge)
            db.flush()
        text = quote.strip()[:500]
        if _evidence_held(db, row.id, text, None, edge.id):
            continue
        _evidence(db, row.library_id, row.id, text, None, edge.id, _TOOL_PASSAGE)
        kept += 1
    prune_library(db, row.library_id)
    db.commit()
    return {"ok": True, "document_id": row.id, "library_id": row.library_id, "kept": kept, "dropped": dropped}


def graph_context_for_tool(db: Session, library_id: int, question: str) -> dict[str, Any]:
    """把问句相关的图谱和原句交出去。回答由外面的模型来写，这里不调用本项目的模型。"""

    library = db.get(KbLibrary, library_id)
    if library is None:
        return {"ok": False, "error": "没有这个库"}
    view = graph_view(db, library_id)
    if not view["nodes"]:
        return {"ok": True, "library_id": library_id, "graph": "", "sources": "", "note": "目录里还没有内容"}
    focused, starts = _focus_view(db, library, question, view, mind_limits(library))
    if not focused["nodes"]:
        return {"ok": True, "library_id": library_id, "graph": "", "sources": "", "note": "目录里没有对上的人和事"}
    return {
        "ok": True,
        "library_id": library_id,
        "graph": _graph_text(focused),
        "sources": _sources_near_graph(db, library, focused, starts),
        "note": "两种写法都在就并列，不要判断哪句算数。",
    }


def prune_library(db: Session, library_id: int) -> None:
    """丢掉已经没有原句的点和边。还被别的资料用着的留下。"""

    evidences = db.scalars(select(KbMindEvidence).where(KbMindEvidence.library_id == library_id)).all()
    node_ids = {row.node_id for row in evidences if row.node_id}
    edge_ids = {row.edge_id for row in evidences if row.edge_id}
    edges = db.scalars(select(KbMindEdge).where(KbMindEdge.library_id == library_id)).all()
    for edge in edges:
        if edge.id in edge_ids:
            node_ids.add(edge.src_id)
            node_ids.add(edge.dst_id)
            continue
        db.delete(edge)
    nodes = db.scalars(select(KbMindNode).where(KbMindNode.library_id == library_id)).all()
    for node in nodes:
        if node.id not in node_ids:
            db.delete(node)


def _transcriptions_url(base_url: str) -> str:
    """把对话地址换成同一家的语音转写地址。"""

    url = (base_url or "").rstrip("/")
    if url.endswith("/audio/transcriptions"):
        return url
    if url.endswith("/chat/completions"):
        url = url[: -len("/chat/completions")].rstrip("/")
    if url.endswith("/v1"):
        return f"{url}/audio/transcriptions"
    return f"{url}/v1/audio/transcriptions"


def _transcribe_file(path: Path) -> str:
    """把音视频发给现有的 AI 接口，只要转写文字。"""

    cfg = load_llm()
    if not cfg["api_key"]:
        raise ValueError("请先在设置里填写 AI Key")
    data = path.read_bytes()
    if len(data) > _MEDIA_BYTES:
        raise ValueError("音视频超过 20MB，这份先跳过")
    response = _post(
        _transcriptions_url(cfg["base_url"]),
        timeout=120,
        headers={"Authorization": f"Bearer {cfg['api_key']}"},
        data={"model": "whisper-1"},
        files={"file": (path.name, data)},
        timeout_message="音视频转写超时，这份先跳过",
    )
    if response.status_code >= 400:
        raise ValueError("音视频转写失败，这份先跳过")
    body = response.json()
    text = body.get("text") if isinstance(body, dict) else ""
    return str(text or "").strip()


def media_text(db: Session, row: KbDocument) -> tuple[str, str]:
    """勾了多模态才转写音视频。文字只留给深度目录，不写回检索正文。"""

    suffix = Path(row.file_name or row.title or "").suffix.lower()
    if suffix not in _MEDIA:
        return "", ""
    cached = db.scalars(select(KbMindMedia).where(KbMindMedia.document_id == row.id)).first()
    digest = (row.file_hash or "")[:64]
    if cached and cached.file_hash == digest and (cached.transcript or "").strip():
        return cached.transcript.strip(), ""
    try:
        path = abs_path(row.library_id, row.rel_path)
        if not path.is_file():
            return "", "找不到音视频原件"
        text = _transcribe_file(path)
    except ValueError as exc:
        return "", str(exc)[:200]
    except Exception:
        return "", "音视频转写失败，这份先跳过"
    if not text:
        return "", "音视频没有转出文字"
    if cached is None:
        cached = KbMindMedia(library_id=row.library_id, document_id=row.id)
        db.add(cached)
    cached.file_hash = digest
    cached.transcript = text[:_TEXT_CAP]
    db.flush()
    return cached.transcript, ""


def drop_document_graph(db: Session, document_id: int) -> None:
    """删资料时清掉只属于这份的图谱记录。"""

    rows = db.scalars(select(KbMindEvidence).where(KbMindEvidence.document_id == document_id)).all()
    libraries = {row.library_id for row in rows}
    db.execute(delete(KbMindEvidence).where(KbMindEvidence.document_id == document_id))
    db.execute(delete(KbMindMedia).where(KbMindMedia.document_id == document_id))
    for library_id in libraries:
        prune_library(db, library_id)


def drop_library_graph(db: Session, library_id: int) -> None:
    """删库时清掉整张图谱。"""

    db.execute(delete(KbMindEvidence).where(KbMindEvidence.library_id == library_id))
    db.execute(delete(KbMindEdge).where(KbMindEdge.library_id == library_id))
    db.execute(delete(KbMindNode).where(KbMindNode.library_id == library_id))
    db.execute(delete(KbMindMedia).where(KbMindMedia.library_id == library_id))


def compile_document(db: Session, row: KbDocument, multimodal: bool) -> dict[str, Any]:
    """只重做变过的段落。没变的点和边留着。不改这份的正文和切片。"""

    source = document_source(db, row, multimodal)
    media_note = ""
    if multimodal:
        transcript, media_note = media_text(db, row)
        if transcript:
            source = f"{source}\n\n{transcript}".strip()[:_TEXT_CAP]
    passages = _passages(source)
    keys = {passage_stamp(part) for part in passages}
    existing = db.scalars(select(KbMindEvidence).where(KbMindEvidence.document_id == row.id)).all()
    for item in existing:
        mark = item.passage_key or ""
        if mark in {"ask", _TOOL_PASSAGE} and quote_supported(item.quote, source):
            continue
        if mark in keys:
            continue
        db.delete(item)
    db.flush()
    prune_library(db, row.library_id)
    if not source.strip():
        db.commit()
        return {"document_id": row.id, "kept": 0, "skipped": media_note or "没有可用正文"}
    if not llm_public().get("has_key"):
        db.commit()
        return {"document_id": row.id, "kept": 0, "skipped": "请先在设置里填写 AI Key"}
    groups = _groups_for(db, row.library_id)
    known = _known_labels(db, row.library_id)
    kept = 0
    fresh = {item.passage_key for item in db.scalars(select(KbMindEvidence).where(KbMindEvidence.document_id == row.id)).all()}
    try:
        for passage in passages:
            mark = passage_stamp(passage)
            if mark in fresh:
                continue
            raw = chat_complete(_prompt(passage, known), timeout=90)
            payload = parse_mind_payload(raw)
            kept += _apply_payload(db, row.library_id, row.id, source, payload, mark, groups)
            fresh.add(mark)
            known = _known_labels(db, row.library_id)
    except ValueError as exc:
        db.rollback()
        return {"document_id": row.id, "kept": 0, "skipped": str(exc)[:200]}
    prune_library(db, row.library_id)
    db.commit()
    skipped = "" if kept or fresh else (media_note or "")
    return {"document_id": row.id, "kept": kept, "skipped": skipped}


def compile_library(db: Session, library: KbLibrary) -> dict[str, Any]:
    """按当前库的资料逐份编译。某一份失败不影响已经写好的其他份。"""

    multimodal = mind_multimodal_enabled(library)
    rows = db.scalars(
        select(KbDocument).where(KbDocument.library_id == library.id, KbDocument.disabled == 0)
    ).all()
    items = [compile_document(db, row, multimodal) for row in rows]
    return {"items": items, "multimodal": multimodal}


def _community_ids(node_ids: list[int], edges: list[tuple[int, int]]) -> dict[int, int]:
    """一层 Louvain：连得紧的点收成一群。单独的点是 -1。提问和页面用同一套。"""

    degree = {node_id: 0 for node_id in node_ids}
    neigh: dict[int, dict[int, int]] = {node_id: {} for node_id in node_ids}
    for src_id, dst_id in edges:
        if src_id == dst_id or src_id not in degree or dst_id not in degree:
            continue
        neigh[src_id][dst_id] = neigh[src_id].get(dst_id, 0) + 1
        neigh[dst_id][src_id] = neigh[dst_id].get(src_id, 0) + 1
        degree[src_id] += 1
        degree[dst_id] += 1
    link_count = sum(degree.values()) / 2
    if link_count <= 0:
        return {node_id: -1 for node_id in node_ids}
    comm = {node_id: node_id for node_id in node_ids}
    total = dict(degree)
    for _round in range(8):
        moved = False
        for node_id in node_ids:
            if degree[node_id] == 0:
                continue
            here = comm[node_id]
            toward: dict[int, int] = {}
            for other, weight in neigh[node_id].items():
                mark = comm[other]
                toward[mark] = toward.get(mark, 0) + weight
            stay = toward.get(here, 0)
            best = here
            best_gain = 0.0
            for mark, weight in toward.items():
                if mark == here:
                    continue
                enter = weight / link_count - (total.get(mark, 0) * degree[node_id]) / (2 * link_count * link_count)
                leave = stay / link_count - ((total[here] - degree[node_id]) * degree[node_id]) / (2 * link_count * link_count)
                gain = enter - leave
                if gain > best_gain:
                    best_gain = gain
                    best = mark
            if best != here:
                total[here] -= degree[node_id]
                total[best] = total.get(best, 0) + degree[node_id]
                comm[node_id] = best
                moved = True
        if not moved:
            break
    groups: dict[int, list[int]] = {}
    for node_id, mark in comm.items():
        groups.setdefault(mark, []).append(node_id)
    numbered: dict[int, int] = {}
    community = 0
    for members in groups.values():
        if len(members) < 2:
            for node_id in members:
                numbered[node_id] = -1
            continue
        for node_id in members:
            numbered[node_id] = community
        community += 1
    return numbered


def graph_view(db: Session, library_id: int) -> dict[str, Any]:
    """给页面看的点和边。社区编号提问时也会用。"""

    nodes = db.scalars(select(KbMindNode).where(KbMindNode.library_id == library_id).order_by(KbMindNode.id.asc())).all()
    edges = db.scalars(select(KbMindEdge).where(KbMindEdge.library_id == library_id).order_by(KbMindEdge.id.asc())).all()
    evidences = db.scalars(
        select(KbMindEvidence).where(KbMindEvidence.library_id == library_id).order_by(KbMindEvidence.id.asc())
    ).all()
    docs = db.scalars(select(KbDocument).where(KbDocument.library_id == library_id)).all()
    titles = {row.id: row.title or row.file_name or "" for row in docs}
    communities = _community_ids([row.id for row in nodes], [(row.src_id, row.dst_id) for row in edges])
    return {
        "nodes": [
            {
                "id": row.id,
                "kind": row.kind,
                "name": row.name,
                "also_names": row.also_names or "",
                "community": communities.get(row.id, -1),
            }
            for row in nodes
        ],
        "edges": [
            {
                "id": row.id,
                "src_id": row.src_id,
                "dst_id": row.dst_id,
                "relation": row.relation,
                "inferred": bool(row.inferred),
            }
            for row in edges
        ],
        "evidence": [
            {
                "id": row.id,
                "document_id": row.document_id,
                "node_id": row.node_id,
                "edge_id": row.edge_id,
                "quote": row.quote,
                "file": titles.get(row.document_id, ""),
            }
            for row in evidences
        ],
        "images": _graph_images(db, {row.document_id for row in evidences if row.document_id}),
    }


def _graph_images(db: Session, doc_ids: set[int]) -> list[dict[str, Any]]:
    """这些资料里抽出的图。点到对应资料时，页面用图上的字对原句。"""

    if not doc_ids:
        return []
    rows = db.scalars(
        select(KbAsset)
        .where(KbAsset.document_id.in_(doc_ids))
        .order_by(KbAsset.document_id.asc(), KbAsset.sort_order.asc(), KbAsset.id.asc())
    ).all()
    items: list[dict[str, Any]] = []
    for row in rows:
        text = " ".join((row.ocr_text or "").split())[:80]
        items.append(
            {
                "id": row.id,
                "document_id": row.document_id,
                "alt": (row.alt_text or "")[:80],
                "page": row.page or 0,
                "url": f"/api/v1/kb/assets/{row.id}/file",
                "text": text,
            }
        )
    return items


def _graph_text(view: dict[str, Any]) -> str:
    """把点和边收成一段文字。别的叫法放在前面，推理时能当成同一个对象。"""

    names = {item["id"]: item["name"] for item in view["nodes"]}
    lines = []
    for node in view["nodes"]:
        also = "、".join(part.strip() for part in (node.get("also_names") or "").splitlines() if part.strip())
        if also:
            lines.append(f"{node['name']} 也叫 {also}")
    for edge in view["edges"]:
        lines.append(
            f"{names.get(edge['src_id'], '')} —{edge['relation']}— {names.get(edge['dst_id'], '')}"
        )
    for item in view["evidence"]:
        lines.append(f"原句：{item['quote']}")
    return "\n".join(lines)


def _node_labels(node: dict[str, Any]) -> list[str]:
    """一个点自己的名字，加上已经收在一起的其他叫法。"""

    labels = [str(node.get("name") or "")]
    labels.extend(str(node.get("also_names") or "").splitlines())
    return [part.strip() for part in labels if part.strip()]


def _names_on_graph(view: dict[str, Any], min_len: int) -> list[str]:
    """图谱上已经有的名字。短于设定的不拿来对。"""

    names: list[str] = []
    seen: set[str] = set()
    least = max(1, min_len)
    for node in view["nodes"]:
        for name in _node_labels(node):
            key = plain_name(name)
            if len(key) < least or key in seen:
                continue
            seen.add(key)
            names.append(name)
    return names


def _question_marks(question: str, min_len: int) -> list[str]:
    """从问句里切出连续的一段段文字。短于设定的不要。"""

    marks: list[str] = []
    seen: set[str] = set()
    least = max(1, min_len)
    pattern = rf"[a-z0-9]{{{least},}}|[\u4e00-\u9fff]{{{least},}}"
    for token in re.findall(pattern, plain_name(question)):
        sizes = range(min(len(token), 12), least - 1, -1)
        for size in sizes:
            pieces = [token] if size == len(token) else [token[index : index + size] for index in range(len(token) - size + 1)]
            for piece in pieces:
                if piece in seen:
                    continue
                seen.add(piece)
                marks.append(piece)
    return marks


def _evidence_node_ids(item: dict[str, Any], edge_ends: dict[int, tuple[int, int]]) -> list[int]:
    """一条原句挂在点上，或挂在一条关系的两端。"""

    if item.get("node_id"):
        return [int(item["node_id"])]
    ends = edge_ends.get(int(item.get("edge_id") or 0))
    if not ends:
        return []
    return [ends[0], ends[1]]


def _start_ids(question: str, view: dict[str, Any], limit: int, min_len: int) -> list[int]:
    """问句点到的人和事。先对名字，对不上再看哪条原句里出现了问句里的字。"""

    asked = plain_name(question)
    least = max(1, min_len)
    direct: list[int] = []
    for node in view["nodes"]:
        if any(len(plain_name(label)) >= least and plain_name(label) in asked for label in _node_labels(node)):
            direct.append(int(node["id"]))
    if direct:
        return direct[:limit]
    edge_ends = {int(edge["id"]): (int(edge["src_id"]), int(edge["dst_id"])) for edge in view["edges"]}
    by_len: dict[int, list[str]] = {}
    for mark in _question_marks(question, min_len):
        by_len.setdefault(len(mark), []).append(mark)
    for length in sorted(by_len, reverse=True):
        ranked: list[tuple[int, list[int]]] = []
        for mark in by_len[length]:
            matched: list[int] = []
            for item in view["evidence"]:
                if mark not in plain_name(str(item.get("quote") or "")):
                    continue
                for node_id in _evidence_node_ids(item, edge_ends):
                    if node_id not in matched:
                        matched.append(node_id)
            if matched:
                ranked.append((len(matched), matched))
        if not ranked:
            continue
        ranked.sort(key=lambda item: item[0])
        ids: list[int] = []
        for _count, matched in ranked:
            for node_id in matched:
                if node_id not in ids:
                    ids.append(node_id)
                if len(ids) >= limit:
                    return ids
        return ids
    return []


def _sentence_span(text: str, pos: int) -> tuple[int, int]:
    """这个字所在的一整句。按句号、问号、换行切开，不按固定字数截。"""

    begin = 0
    for mark in "。！？\n；":
        found = text.rfind(mark, 0, pos)
        if found + 1 > begin:
            begin = found + 1
    end = len(text)
    for mark in "。！？\n；":
        found = text.find(mark, pos)
        if 0 <= found < end:
            end = found + 1
    return begin, end


def _nearest_ids(sentence: str, mark: str, labels: list[tuple[str, int]]) -> list[tuple[int, int]]:
    """一句里离这个词最近的点。被更长的名字包住的短名字不算。"""

    folded = plain_name(sentence)
    mark_at = folded.find(plain_name(mark))
    found_keys = [key for key, _node_id in labels if key in folded]
    ranked: list[tuple[int, int]] = []
    seen: set[int] = set()
    for key, node_id in labels:
        if key not in found_keys or node_id in seen:
            continue
        if any(key != other and key in other for other in found_keys):
            continue
        at = folded.find(key)
        ranked.append((abs(at - (mark_at if mark_at >= 0 else 0)), node_id))
        seen.add(node_id)
    ranked.sort(key=lambda item: item[0])
    return ranked


def _starts_beside_question(
    db: Session,
    library: KbLibrary,
    question: str,
    view: dict[str, Any],
    limit: int,
    min_len: int,
) -> list[int]:
    """问句里的字落在哪一句，就从这一句里最近的点出发。"""

    least = max(1, min_len)
    labels: list[tuple[str, int]] = []
    for node in view["nodes"]:
        for label in _node_labels(node):
            key = plain_name(label)
            if len(key) >= least:
                labels.append((key, int(node["id"])))
    if not labels:
        return []
    rows = db.scalars(
        select(KbDocument).where(KbDocument.library_id == library.id, KbDocument.disabled == 0)
    ).all()
    blobs = [f"{row.search_text or ''}\n{row.clean_text or ''}" for row in rows]
    asked = plain_name(question)
    chosen: list[int] = []
    best_rank: tuple[int, int] | None = None
    for mark in _question_marks(question, min_len):
        place = asked.find(mark)
        if place < 0:
            continue
        nearest: dict[int, int] = {}
        for blob in blobs:
            start = 0
            while True:
                pos = blob.find(mark, start)
                if pos < 0:
                    break
                begin, end = _sentence_span(blob, pos)
                for dist, node_id in _nearest_ids(blob[begin:end], mark, labels):
                    old = nearest.get(node_id)
                    if old is None or dist < old:
                        nearest[node_id] = dist
                start = pos + max(len(mark), 1)
        if not nearest:
            continue
        ids = [node_id for node_id, _dist in sorted(nearest.items(), key=lambda item: item[1])]
        rank = (place, len(ids))
        if best_rank is None or rank < best_rank:
            best_rank = rank
            chosen = ids
    return chosen[:limit]


def _focus_view(
    db: Session,
    library: KbLibrary,
    question: str,
    view: dict[str, Any],
    limits: dict[str, int],
) -> tuple[dict[str, Any], list[int]]:
    """先收下问句所在的社区，再沿关系走出这一群。只留下这些点和原句。"""

    start_limit = limits["starts"]
    node_limit = limits["node_cap"]
    min_len = limits["name_len"]
    starts = _start_ids(question, view, start_limit, min_len) or _starts_beside_question(
        db, library, question, view, start_limit, min_len
    )
    empty = {"nodes": [], "edges": [], "evidence": []}
    if not starts:
        return empty, []
    comm_of = {int(node["id"]): int(node.get("community") if node.get("community") is not None else -1) for node in view["nodes"]}
    wanted = {comm_of.get(node_id, -1) for node_id in starts}
    wanted.discard(-1)
    node_ids = set(starts)
    for node in view["nodes"]:
        if comm_of.get(int(node["id"]), -1) not in wanted:
            continue
        node_ids.add(int(node["id"]))
        if len(node_ids) >= node_limit:
            break
    edge_ids: set[int] = set()
    for edge in view["edges"]:
        if int(edge["src_id"]) in node_ids and int(edge["dst_id"]) in node_ids:
            edge_ids.add(int(edge["id"]))
    frontier = set(node_ids)
    for _step in range(limits["hops"]):
        nxt: set[int] = set()
        for edge in view["edges"]:
            src_id = int(edge["src_id"])
            dst_id = int(edge["dst_id"])
            if src_id not in frontier and dst_id not in frontier:
                continue
            edge_ids.add(int(edge["id"]))
            for side in (src_id, dst_id):
                if side not in node_ids:
                    node_ids.add(side)
                    nxt.add(side)
            if len(node_ids) >= node_limit:
                break
        frontier = nxt
        if not frontier or len(node_ids) >= node_limit:
            break
    focused = {
        "nodes": [node for node in view["nodes"] if int(node["id"]) in node_ids],
        "edges": [edge for edge in view["edges"] if int(edge["id"]) in edge_ids],
        "evidence": [
            item
            for item in view["evidence"]
            if int(item.get("node_id") or 0) in node_ids or int(item.get("edge_id") or 0) in edge_ids
        ],
    }
    return focused, starts


def _windows_for(text: str, names: list[str]) -> str:
    """名字所在的整句。同一句只留一次，不按字数砍掉后半句。"""

    spans: list[tuple[int, int]] = []
    for name in names:
        start = 0
        while True:
            pos = text.find(name, start)
            if pos < 0:
                break
            spans.append(_sentence_span(text, pos))
            start = pos + max(len(name), 1)
    if not spans:
        return ""
    spans.sort()
    merged: list[tuple[int, int]] = []
    for begin, end in spans:
        if merged and begin <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((begin, end))
    pieces = [text[begin:end].strip() for begin, end in merged if text[begin:end].strip()]
    return "\n".join(pieces)


def _sources_near_graph(
    db: Session,
    library: KbLibrary,
    view: dict[str, Any],
    prefer_ids: list[int] | None = None,
) -> str:
    """只摘这几步里的名字附近的正文。问句对上的点先看。不走原来的检索。"""

    names = _names_on_graph(view, mind_limits(library)["name_len"])
    if not names:
        return ""
    prefer_names = [name for node in view["nodes"] if int(node["id"]) in set(prefer_ids or []) for name in _node_labels(node)]
    multimodal = mind_multimodal_enabled(library)
    rows = db.scalars(
        select(KbDocument)
        .where(KbDocument.library_id == library.id, KbDocument.disabled == 0)
        .order_by(KbDocument.id.asc())
    ).all()

    def _rank(row: KbDocument) -> int:
        blob = f"{row.title or ''}\n{row.file_name or ''}\n{row.search_text or ''}\n{row.clean_text or ''}"
        return 0 if any(name in blob for name in prefer_names) else 1

    parts: list[str] = []
    for row in sorted(rows, key=_rank):
        blob = f"{row.title or ''}\n{row.file_name or ''}\n{row.search_text or ''}\n{row.clean_text or ''}"
        if not any(name in blob for name in names):
            continue
        text = document_source(db, row, multimodal)
        chunk = _windows_for(text, names)
        if not chunk:
            continue
        block = f"【{row.title or row.file_name or '未命名'}】\n{chunk}"
        parts.append(block)
    return "\n\n".join(parts)


def ask_graph(db: Session, library: KbLibrary, question: str, hops: int | None = None) -> dict[str, Any]:
    """沿图谱回答。没有依据就停，不改去走原来的检索。"""

    question = (question or "").strip()
    limits = mind_limits(library)
    if hops is not None:
        limits["hops"] = _limit_number(hops, 3, 1, 8)
    view = graph_view(db, library.id)
    if not view["nodes"]:
        return {"answer": "目录里还没有内容。请先整理深度目录。", "hops": []}
    if not llm_public().get("has_key"):
        return {"answer": "请先在设置里填写 AI Key。", "hops": []}
    focused, starts = _focus_view(db, library, question, view, limits)
    if not focused["nodes"]:
        return {"answer": "目录里没有对上的人和事，到这里停下。", "hops": []}
    near = _sources_near_graph(db, library, focused, starts)
    messages = [
        {
            "role": "system",
            "content": (
                "你沿图谱回答。图谱先是问句所在的那一群连得紧的点，再沿关系走出这一群。"
                "先把同一个对象的不同叫法当成同一个，再把这几跳合成结论。"
                "问句只说了大类、没点名是哪一种时，把对得上的几种按原文叫法分成几跳，不要用一种顶替另一种，也不要只挑一个。"
                "图谱里没有现成的边时，只有下面正文里真有原句，才可以补一条隐藏关联。"
                "原文里写了就要写进答案，不要因为像个人信息就整段不说。"
                "两种写法都在就并列，不要判断哪句算数。"
                "只返回 JSON：{\"answer\":\"\",\"hops\":[{\"from\":\"\",\"relation\":\"\",\"to\":\"\",\"quote\":\"\"}],"
                "\"new_edges\":[{\"src\":\"\",\"dst\":\"\",\"relation\":\"\",\"quote\":\"\"}]}"
            ),
        },
        {
            "role": "user",
            "content": (
                f"问题：{question}\n\n图谱：\n{_graph_text(focused)}"
                + (f"\n\n正文：\n{near}" if near else "")
            ),
        },
    ]
    try:
        raw = chat_complete(messages, timeout=90)
    except ValueError as exc:
        return {"answer": str(exc)[:200], "hops": []}
    answer, hops, new_edges = _read_answer(raw)
    added = _save_new_edges(db, library.id, library, new_edges)
    if added:
        db.commit()
    if not answer:
        answer = "目录里没有足够的依据，到这里停下。"
    return {"answer": answer, "hops": hops}


def _read_answer(raw: str) -> tuple[str, list[dict], list[dict]]:
    text = (raw or "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        return "", [], []
    try:
        data = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        return "", [], []
    if not isinstance(data, dict):
        return "", [], []
    hops = _dicts(data.get("hops"))
    return str(data.get("answer") or "").strip(), hops, _dicts(data.get("new_edges"))


def _document_for_quote(db: Session, rows: list[KbDocument], library: KbLibrary, quote: str) -> int | None:
    """隐藏关联记在原句真正所在的那份资料上。"""

    multimodal = mind_multimodal_enabled(library)
    for row in rows:
        if quote_supported(quote, document_source(db, row, multimodal)):
            return row.id
    return None


def _save_new_edges(db: Session, library_id: int, library: KbLibrary, edges: list[dict]) -> int:
    """提问时补上的隐藏关联。原句对不上整份资料就不收。"""

    added = 0
    rows = db.scalars(select(KbDocument).where(KbDocument.library_id == library_id)).all()
    if not rows:
        return 0
    for item in edges:
        quote = str(item.get("quote") or "")
        document_id = _document_for_quote(db, rows, library, quote)
        if document_id is None:
            continue
        groups = _groups_for(db, library_id)
        src = _node(db, library_id, "entity", str(item.get("src") or ""), groups)
        dst = _node(db, library_id, "entity", str(item.get("dst") or ""), groups)
        if src is None or dst is None or src.id == dst.id:
            continue
        relation = str(item.get("relation") or "相关")[:80]
        quote_text = quote.strip()[:500]
        edge = db.scalar(
            select(KbMindEdge).where(
                KbMindEdge.library_id == library_id,
                KbMindEdge.src_id == src.id,
                KbMindEdge.dst_id == dst.id,
                KbMindEdge.relation == relation,
            )
        )
        if edge is None:
            edge = KbMindEdge(
                library_id=library_id,
                src_id=src.id,
                dst_id=dst.id,
                relation=relation,
                inferred=1,
            )
            db.add(edge)
            db.flush()
        held = db.scalar(
            select(KbMindEvidence.id).where(
                KbMindEvidence.edge_id == edge.id,
                KbMindEvidence.quote == quote_text,
            )
        )
        if held is not None:
            continue
        _evidence(db, library_id, document_id, quote, None, edge.id, "ask")
        added += 1
    return added
