"""深度目录：把资料编译成实体、事件、关系、证据。提问只走这张图，不走原来的检索。"""

from __future__ import annotations

import json
import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.ai import chat_complete, llm_public
from app.kb.models import KbAsset, KbDocument, KbLibrary, KbMindEdge, KbMindEvidence, KbMindNode

_PASSAGE = 1400
_PASSAGES = 6
_TEXT_CAP = 9000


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

    try:
        data = json.loads(row.extra or "{}")
    except json.JSONDecodeError:
        return False
    return bool(data.get("mind_multimodal")) if isinstance(data, dict) else False


def set_mind_multimodal(row: KbLibrary, enabled: bool) -> None:
    """只改深度目录的开关，不改库里其他附加记录。"""

    try:
        data = json.loads(row.extra or "{}")
    except json.JSONDecodeError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    data["mind_multimodal"] = bool(enabled)
    row.extra = json.dumps(data, ensure_ascii=False)


def document_source(db: Session, row: KbDocument, multimodal: bool) -> str:
    """深度目录要读的字。不写回左边的正文和切片。"""

    parts: list[str] = []
    body = (row.clean_text or row.search_text or "").strip()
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
    return "\n\n".join(parts)[:_TEXT_CAP]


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


def _node(db: Session, library_id: int, kind: str, name: str) -> KbMindNode | None:
    label = (name or "").strip()[:200]
    if not label:
        return None
    row = db.scalar(
        select(KbMindNode).where(
            KbMindNode.library_id == library_id,
            KbMindNode.kind == kind,
            KbMindNode.name == label,
        )
    )
    if row is not None:
        return row
    row = KbMindNode(library_id=library_id, kind=kind, name=label)
    db.add(row)
    db.flush()
    return row


def _evidence(db: Session, library_id: int, document_id: int, quote: str, node_id: int | None, edge_id: int | None) -> None:
    db.add(
        KbMindEvidence(
            library_id=library_id,
            document_id=document_id,
            node_id=node_id,
            edge_id=edge_id,
            quote=(quote or "").strip()[:500],
        )
    )


def _apply_payload(db: Session, library_id: int, document_id: int, source: str, payload: dict[str, list]) -> int:
    """把对得上原句的条目写进图谱。返回收下的条数。"""

    kept = 0
    for item in payload["entities"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        node = _node(db, library_id, "entity", str(item.get("name") or ""))
        if node is None:
            continue
        _evidence(db, library_id, document_id, quote, node.id, None)
        kept += 1
    for item in payload["events"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        node = _node(db, library_id, "event", str(item.get("name") or ""))
        if node is None:
            continue
        _evidence(db, library_id, document_id, quote, node.id, None)
        kept += 1
    for item in payload["aliases"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        left = _node(db, library_id, "entity", str(item.get("name") or ""))
        right = _node(db, library_id, "entity", str(item.get("same_as") or ""))
        if left is None or right is None or left.id == right.id:
            continue
        edge = KbMindEdge(library_id=library_id, src_id=left.id, dst_id=right.id, relation="别称", inferred=1)
        db.add(edge)
        db.flush()
        _evidence(db, library_id, document_id, quote, None, edge.id)
        kept += 1
    for item in payload["relations"]:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        src = _node(db, library_id, "entity", str(item.get("src") or ""))
        dst = _node(db, library_id, "entity", str(item.get("dst") or ""))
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
        _evidence(db, library_id, document_id, quote, None, edge.id)
        kept += 1
    return kept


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


def drop_document_graph(db: Session, document_id: int) -> None:
    """删资料时清掉只属于这份的图谱记录。"""

    rows = db.scalars(select(KbMindEvidence).where(KbMindEvidence.document_id == document_id)).all()
    libraries = {row.library_id for row in rows}
    db.execute(delete(KbMindEvidence).where(KbMindEvidence.document_id == document_id))
    for library_id in libraries:
        prune_library(db, library_id)


def drop_library_graph(db: Session, library_id: int) -> None:
    """删库时清掉整张图谱。"""

    db.execute(delete(KbMindEvidence).where(KbMindEvidence.library_id == library_id))
    db.execute(delete(KbMindEdge).where(KbMindEdge.library_id == library_id))
    db.execute(delete(KbMindNode).where(KbMindNode.library_id == library_id))


def compile_document(db: Session, row: KbDocument, multimodal: bool) -> dict[str, Any]:
    """重编译一份资料里受影响的点和边。不改这份的正文和切片。"""

    source = document_source(db, row, multimodal)
    db.execute(delete(KbMindEvidence).where(KbMindEvidence.document_id == row.id))
    prune_library(db, row.library_id)
    if not source.strip():
        db.commit()
        return {"document_id": row.id, "kept": 0, "skipped": "没有可用正文"}
    if not llm_public().get("has_key"):
        db.commit()
        return {"document_id": row.id, "kept": 0, "skipped": "请先在设置里填写 AI Key"}
    known = [
        item.name
        for item in db.scalars(select(KbMindNode).where(KbMindNode.library_id == row.library_id)).all()
    ]
    kept = 0
    try:
        for passage in _passages(source):
            raw = chat_complete(_prompt(passage, known), timeout=90)
            payload = parse_mind_payload(raw)
            kept += _apply_payload(db, row.library_id, row.id, source, payload)
            known = [
                item.name
                for item in db.scalars(select(KbMindNode).where(KbMindNode.library_id == row.library_id)).all()
            ]
    except ValueError as exc:
        db.rollback()
        return {"document_id": row.id, "kept": 0, "skipped": str(exc)[:200]}
    prune_library(db, row.library_id)
    db.commit()
    return {"document_id": row.id, "kept": kept, "skipped": ""}


def compile_library(db: Session, library: KbLibrary) -> dict[str, Any]:
    """按当前库的资料逐份编译。某一份失败不影响已经写好的其他份。"""

    multimodal = mind_multimodal_enabled(library)
    rows = db.scalars(
        select(KbDocument).where(KbDocument.library_id == library.id, KbDocument.disabled == 0)
    ).all()
    items = [compile_document(db, row, multimodal) for row in rows]
    return {"items": items, "multimodal": multimodal}


def graph_view(db: Session, library_id: int) -> dict[str, Any]:
    """给页面看的点和边。"""

    nodes = db.scalars(select(KbMindNode).where(KbMindNode.library_id == library_id).order_by(KbMindNode.id.asc())).all()
    edges = db.scalars(select(KbMindEdge).where(KbMindEdge.library_id == library_id).order_by(KbMindEdge.id.asc())).all()
    evidences = db.scalars(
        select(KbMindEvidence).where(KbMindEvidence.library_id == library_id).order_by(KbMindEvidence.id.asc())
    ).all()
    return {
        "nodes": [{"id": row.id, "kind": row.kind, "name": row.name} for row in nodes],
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
            }
            for row in evidences
        ],
    }


def _graph_text(view: dict[str, Any]) -> str:
    names = {item["id"]: item["name"] for item in view["nodes"]}
    lines = []
    for edge in view["edges"]:
        lines.append(
            f"{names.get(edge['src_id'], '')} —{edge['relation']}— {names.get(edge['dst_id'], '')}"
        )
    for item in view["evidence"]:
        lines.append(f"原句：{item['quote']}")
    return "\n".join(lines)[:12000]


def ask_graph(db: Session, library: KbLibrary, question: str) -> dict[str, Any]:
    """沿图谱回答。没有依据就停，不改去走原来的检索。"""

    question = (question or "").strip()
    view = graph_view(db, library.id)
    if not view["nodes"]:
        return {"answer": "目录里还没有内容。请先整理深度目录。", "hops": []}
    if not llm_public().get("has_key"):
        return {"answer": "请先在设置里填写 AI Key。", "hops": []}
    messages = [
        {
            "role": "system",
            "content": (
                "你只根据给出的图谱回答。可以沿关系多跳，再把几跳合成结论。"
                "图谱里没有现成的边时，只有下面正文里真有原句，才可以补一条隐藏关联。"
                "两种写法都在就并列，不要判断哪句算数。"
                "只返回 JSON：{\"answer\":\"\",\"hops\":[{\"from\":\"\",\"relation\":\"\",\"to\":\"\",\"quote\":\"\"}],"
                "\"new_edges\":[{\"src\":\"\",\"dst\":\"\",\"relation\":\"\",\"quote\":\"\"}]}"
            ),
        },
        {"role": "user", "content": f"问题：{question}\n\n图谱：\n{_graph_text(view)}"},
    ]
    try:
        raw = chat_complete(messages, timeout=90)
    except ValueError as exc:
        return {"answer": str(exc)[:200], "hops": []}
    answer, hops, new_edges = _read_answer(raw)
    sources = _library_sources(db, library)
    added = _save_new_edges(db, library.id, library, sources, new_edges)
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


def _library_sources(db: Session, library: KbLibrary) -> str:
    multimodal = mind_multimodal_enabled(library)
    rows = db.scalars(select(KbDocument).where(KbDocument.library_id == library.id, KbDocument.disabled == 0)).all()
    parts = []
    for row in rows[:12]:
        text = document_source(db, row, multimodal)
        if text:
            parts.append(text[:1500])
    return "\n".join(parts)


def _document_for_quote(db: Session, rows: list[KbDocument], library: KbLibrary, quote: str) -> int | None:
    """隐藏关联记在原句真正所在的那份资料上。"""

    multimodal = mind_multimodal_enabled(library)
    for row in rows:
        if quote_supported(quote, document_source(db, row, multimodal)):
            return row.id
    return None


def _save_new_edges(db: Session, library_id: int, library: KbLibrary, source: str, edges: list[dict]) -> int:
    """提问时补上的隐藏关联。原句对不上就不收。"""

    added = 0
    rows = db.scalars(select(KbDocument).where(KbDocument.library_id == library_id)).all()
    if not rows:
        return 0
    for item in edges:
        quote = str(item.get("quote") or "")
        if not quote_supported(quote, source):
            continue
        document_id = _document_for_quote(db, rows, library, quote)
        if document_id is None:
            continue
        src = _node(db, library_id, "entity", str(item.get("src") or ""))
        dst = _node(db, library_id, "entity", str(item.get("dst") or ""))
        if src is None or dst is None or src.id == dst.id:
            continue
        edge = KbMindEdge(
            library_id=library_id,
            src_id=src.id,
            dst_id=dst.id,
            relation=str(item.get("relation") or "相关")[:80],
            inferred=1,
        )
        db.add(edge)
        db.flush()
        _evidence(db, library_id, document_id, quote, None, edge.id)
        added += 1
    return added
