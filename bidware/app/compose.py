"""目录、全局事实、正文和 Word。提示词与选项都在 config 里。"""

from __future__ import annotations

import json
import threading
import uuid
from typing import Any

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Mm, Pt

from app.catalog import anonymous_attr, content_modes, outline_attrs, read_prompt
from app.config import fill_prompt, phrase
from app.llm import complete
from app import store


_lock = threading.Lock()
_running: set[str] = set()
_pause: set[str] = set()


def _parse_blob(project_id: str) -> str:
    parts = []
    for item in store.list_results(project_id):
        if item.get("status") == "error":
            continue
        content = str(item.get("content") or "").strip()
        if not content:
            continue
        parts.append(f"【{item.get('label') or item.get('id')}】\n{content}")
    return store.clip_text("\n\n".join(parts))


def _missing_rule(project: dict[str, Any]) -> str:
    from app.catalog import writing_options

    mode_id = str(project.get("missing_mode") or "")
    for item in writing_options()["missing_modes"]:
        if item["id"] == mode_id:
            return item["description"]
    return ""


def _ids(rows: list[dict[str, Any]]) -> str:
    return "、".join(f"{item['id']}（{item['label']}）" for item in rows)


def _load_json_text(raw: str) -> Any:
    body = raw.strip()
    if body.startswith("```"):
        lines = body.splitlines()[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        body = "\n".join(lines).strip()
    start = body.find("{")
    end = body.rfind("}")
    if start >= 0 and end > start:
        body = body[start : end + 1]
    try:
        return json.loads(body)
    except json.JSONDecodeError as exc:
        raise ValueError("模型返回的格式不对") from exc


def _known(rows: list[dict[str, Any]]) -> set[str]:
    return {item["id"] for item in rows}


def _normalize_nodes(raw: Any) -> list[dict[str, Any]]:
    attrs = _known(outline_attrs())
    modes = _known(content_modes())
    default_attr = outline_attrs()[0]["id"] if outline_attrs() else ""
    default_mode = content_modes()[0]["id"] if content_modes() else ""

    def walk(items: Any) -> list[dict[str, Any]]:
        found = []
        if not isinstance(items, list):
            return found
        for item in items:
            if not isinstance(item, dict):
                continue
            title = str(item.get("title") or "").strip()
            if not title:
                continue
            attr = str(item.get("attr") or "")
            mode = str(item.get("content_mode") or "")
            found.append(
                {
                    "id": str(item.get("id") or uuid.uuid4().hex[:8]),
                    "title": title,
                    "attr": attr if attr in attrs else default_attr,
                    "content_mode": mode if mode in modes else default_mode,
                    "children": walk(item.get("children")),
                }
            )
        return found

    nodes = raw.get("nodes") if isinstance(raw, dict) else raw
    return walk(nodes)


def start_outline(project_id: str) -> dict[str, Any]:
    """按解析结果生成目录。已经在跑别的任务就拒绝。"""

    project = store.get_project(project_id)
    if project.get("parse", {}).get("status") != "done":
        raise ValueError("请先完成招标文件解析")
    _begin(project_id, "outline_job")
    threading.Thread(target=_outline, args=(project_id,), daemon=True).start()
    return store.public_project(store.get_project(project_id))


def _outline(project_id: str) -> None:
    try:
        project = store.get_project(project_id)
        from app.catalog import mode_by_id

        mode = mode_by_id(str(project.get("mode") or ""))
        prompt = fill_prompt(
            read_prompt("outline"),
            parse=_parse_blob(project_id),
            mode_label=str(mode["label"]) if mode else "",
            section_name=str(project.get("section_name") or "未分标段"),
            attr_ids=_ids(outline_attrs()),
            content_mode_ids=_ids(content_modes()),
            source_rule=_source_rule(project, "outline_rule"),
            source=_source_text(project),
            knowledge=_knowledge(project),
            credential=_credential(False),
        )
        nodes = _normalize_nodes(_load_json_text(complete(prompt)))
        if not nodes:
            raise ValueError("没有生成出目录")
        store.save_outline(project_id, nodes)
        _finish(project_id, "outline_job", "done", "")
    except Exception as exc:
        _finish(project_id, "outline_job", "error", str(exc))
    finally:
        _end(project_id)


def save_outline(project_id: str, nodes: Any) -> list[dict[str, Any]]:
    cleaned = _normalize_nodes({"nodes": nodes})
    if not cleaned:
        raise ValueError("目录至少要有一节")
    store.save_outline(project_id, cleaned)
    return cleaned


def start_facts(project_id: str) -> dict[str, Any]:
    project = store.get_project(project_id)
    if not store.load_outline(project_id):
        raise ValueError("请先保存目录")
    _begin(project_id, "facts_job")
    threading.Thread(target=_facts, args=(project_id,), daemon=True).start()
    return store.public_project(store.get_project(project_id))


def _facts(project_id: str) -> None:
    try:
        project = store.get_project(project_id)
        prompt = fill_prompt(
            read_prompt("facts"),
            parse=_parse_blob(project_id),
            knowledge=_knowledge(project),
            credential=_credential(False),
        )
        raw = _load_json_text(complete(prompt))
        items = _normalize_facts(raw.get("items") if isinstance(raw, dict) else [])
        if not items:
            raise ValueError("没有整理出全局事实")
        store.save_facts(project_id, items)
        _finish(project_id, "facts_job", "done", "")
    except Exception as exc:
        _finish(project_id, "facts_job", "error", str(exc))
    finally:
        _end(project_id)


def _normalize_facts(raw: Any) -> list[dict[str, str]]:
    found = []
    if not isinstance(raw, list):
        return found
    for item in raw:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "").strip()
        if not label:
            continue
        found.append(
            {
                "id": str(item.get("id") or uuid.uuid4().hex[:8]),
                "label": label,
                "value": str(item.get("value") or "").strip(),
            }
        )
    return found


def save_facts(project_id: str, items: Any, clear_drafts: bool) -> list[dict[str, str]]:
    """保存事实。已有正文时必须明确是否清空。"""

    cleaned = _normalize_facts(items)
    if not cleaned:
        raise ValueError("至少留一条全局事实")
    if store.list_drafts(project_id) and not clear_drafts:
        raise ValueError("已有正文。保存事实会清空正文，请确认后再保存")
    store.save_facts(project_id, cleaned)
    if clear_drafts:
        store.clear_drafts(project_id)
    return cleaned


def start_draft(project_id: str, replace: bool) -> dict[str, Any]:
    if not store.load_facts(project_id):
        raise ValueError("请先保存全局事实")
    if replace:
        store.clear_drafts(project_id)
    _pause.discard(project_id)
    _begin(project_id, "draft_job")
    threading.Thread(target=_draft, args=(project_id,), daemon=True).start()
    return store.public_project(store.get_project(project_id))


def pause_draft(project_id: str) -> dict[str, Any]:
    project = store.get_project(project_id)
    if project.get("draft_job", {}).get("status") != "running":
        raise ValueError("现在没有在写正文")
    _pause.add(project_id)
    return store.public_project(project)


def _draft(project_id: str) -> None:
    try:
        project = store.get_project(project_id)
        done = {item["id"] for item in store.list_drafts(project_id) if item.get("status") == "success"}
        for node, _depth in store.walk_leaves(store.load_outline(project_id)):
            if project_id in _pause:
                _finish(project_id, "draft_job", "paused", "已暂停。可以继续写剩下的节。")
                return
            if node["id"] in done:
                continue
            project = store.get_project(project_id)
            job = dict(project.get("draft_job") or {})
            job["current"] = node["id"]
            project["draft_job"] = job
            store.save_project(project)
            _write_node(project, node)
        _finish(project_id, "draft_job", "done", "")
    except Exception as exc:
        _finish(project_id, "draft_job", "error", str(exc))
    finally:
        _pause.discard(project_id)
        _end(project_id)


def rewrite_draft(project_id: str, node_id: str, note: str = "") -> dict[str, Any]:
    """按补充要求重写一节。要求只用于这一次，不写进标书设置。"""

    project = store.get_project(project_id)
    node = _find_node(store.load_outline(project_id), node_id)
    if node is None:
        raise ValueError("没有这一节")
    _begin(project_id, "draft_job")
    threading.Thread(target=_rewrite, args=(project_id, node_id, note), daemon=True).start()
    return store.public_project(project)


def _rewrite(project_id: str, node_id: str, note: str = "") -> None:
    try:
        project = store.get_project(project_id)
        node = _find_node(store.load_outline(project_id), node_id)
        if node is None:
            raise ValueError("没有这一节")
        job = dict(project.get("draft_job") or {})
        job["current"] = node_id
        project["draft_job"] = job
        store.save_project(project)
        _write_node(project, node, note)
        _finish(project_id, "draft_job", "done", "")
    except Exception as exc:
        _finish(project_id, "draft_job", "error", str(exc))
    finally:
        _end(project_id)


def _write_node(project: dict[str, Any], node: dict[str, Any], note: str = "") -> None:
    mode = _mode_of(str(node.get("content_mode") or ""))
    if mode and not mode.get("generate"):
        content = mode["template"]
        status = "success"
        error = ""
    else:
        try:
            content = complete(_section_prompt(project, node, note))
            status = "success"
            error = ""
        except ValueError as exc:
            if str(exc) == phrase("no_model"):
                raise
            content = ""
            status = "error"
            error = str(exc)
    short = False
    figure: dict[str, str] = {}
    if status == "success" and (mode is None or mode.get("generate")):
        content, short = _repair_short(project, node, content, note)
        from app.figure import build_figure

        figure = build_figure(project, node, content) or {}
    else:
        path = store.figure_path(str(project["id"]), str(node["id"]))
        if path.is_file():
            path.unlink()
    store.save_draft(
        str(project["id"]),
        {
            "id": node["id"],
            "title": node.get("title") or "",
            "content": content,
            "status": status,
            "error": error,
            "short": short,
            "figure": figure,
        },
    )


def _repair_short(project: dict[str, Any], node: dict[str, Any], content: str, note: str) -> tuple[str, bool]:
    """字数不到配置比例时，只再补写一次。补不成也留下原文。"""

    from app.catalog import writing_options

    options = writing_options()
    target = int(project.get("section_words") or 0)
    ratio = int(options.get("repair_ratio") or 0)
    if not project.get("word_repair") or target <= 0 or ratio <= 0:
        return content, False
    minimum = target * ratio // 100
    if len(content.strip()) >= minimum:
        return content, False
    try:
        longer = complete(_repair_prompt(project, node, content, note)).strip()
    except ValueError as exc:
        if str(exc) == phrase("no_model"):
            raise
        return content, True
    text = longer or content
    return text, len(text.strip()) < minimum


def _repair_prompt(project: dict[str, Any], node: dict[str, Any], content: str, note: str) -> str:
    hide_name = bool(project.get("anonymous")) and str(node.get("attr") or "") == anonymous_attr()
    anonymous = "这一节不要出现公司名和人员姓名。" if hide_name else "可以写出全局事实里的单位名称。"
    facts = "\n".join(f"{item['label']}：{item['value']}" for item in store.load_facts(str(project["id"])))
    return fill_prompt(
        read_prompt("repair"),
        title=str(node.get("title") or ""),
        word_rule=_word_rule(project),
        missing_rule=_missing_rule(project),
        anonymous_rule=anonymous,
        rewrite_note=_rewrite_note(note),
        credential=_credential(hide_name),
        facts=facts,
        content=content,
    )


def _section_prompt(project: dict[str, Any], node: dict[str, Any], note: str = "") -> str:
    attr = next((item for item in outline_attrs() if item["id"] == node.get("attr")), None)
    hide_name = bool(project.get("anonymous")) and str(node.get("attr") or "") == anonymous_attr()
    anonymous = "这一节不要出现公司名和人员姓名。" if hide_name else "可以写出全局事实里的单位名称。"
    facts = "\n".join(f"{item['label']}：{item['value']}" for item in store.load_facts(str(project["id"])))
    return fill_prompt(
        read_prompt("section"),
        title=str(node.get("title") or ""),
        attr_label=str(attr["label"]) if attr else "",
        missing_rule=_missing_rule(project),
        word_rule=_word_rule(project),
        anonymous_rule=anonymous,
        rewrite_note=_rewrite_note(note),
        facts=facts,
        parse=_parse_blob(str(project["id"])),
        source_rule=_source_rule(project, "section_rule"),
        source=_source_text(project),
        knowledge=_knowledge(project),
        credential=_credential(hide_name),
        figure_rule=_figure_rule(project),
    )


def _word_rule(project: dict[str, Any]) -> str:
    """把全文和每节字数说清楚。0 表示那一项先不限制。"""

    from app.catalog import writing_options

    options = writing_options()
    low = int(project.get("word_min") or 0)
    high = int(project.get("word_max") or 0)
    section = int(project.get("section_words") or 0)
    parts = []
    if low and high:
        parts.append(fill_prompt(options["word_both"], word_min=str(low), word_max=str(high)))
    elif low:
        parts.append(fill_prompt(options["word_min_only"], word_min=str(low)))
    elif high:
        parts.append(fill_prompt(options["word_max_only"], word_max=str(high)))
    if section:
        parts.append(fill_prompt(options["section_words_rule"], section_words=str(section)))
    return "".join(parts) if parts else str(options.get("word_empty") or "")


def _rewrite_note(note: str) -> str:
    from app.catalog import writing_options

    options = writing_options()
    text = note.strip()
    limit = int(options.get("rewrite_chars") or 0)
    if limit > 0 and len(text) > limit:
        text = text[:limit]
    return text or str(options.get("rewrite_empty") or "")


def _credential(hide_names: bool) -> str:
    from app.credential import prompt_text

    return prompt_text(hide_names)


def _knowledge(project: dict[str, Any]) -> str:
    from app.library import bundle

    return bundle(project.get("knowledge_ids") or [])


def _figure_rule(project: dict[str, Any]) -> str:
    from app.figure import rule_for

    return rule_for(project)


def _source_rule(project: dict[str, Any], key: str) -> str:
    """按配置决定旧方案怎么用。没传文件就用空规则。"""

    from app.catalog import writing_options

    options = writing_options()
    mode_id = str(project.get("source_mode") or "")
    mode = next((item for item in options["source_modes"] if item["id"] == mode_id), None)
    text = store.read_source_text(str(project.get("id") or "")).strip()
    if mode is None or not mode.get("use_file") or not text:
        empty = options["source_empty"]
        return str(empty.get(key) or "")
    return str(mode.get(key) or "")


def _source_text(project: dict[str, Any]) -> str:
    from app.catalog import writing_options

    options = writing_options()
    mode_id = str(project.get("source_mode") or "")
    mode = next((item for item in options["source_modes"] if item["id"] == mode_id), None)
    if mode is None or not mode.get("use_file"):
        return "没有使用旧方案。"
    text = store.read_source_text(str(project.get("id") or "")).strip()
    if not text:
        return "没有上传旧方案。"
    return store.clip_text(text)


def _mode_of(mode_id: str) -> dict[str, Any] | None:
    for item in content_modes():
        if item["id"] == mode_id:
            return item
    return None


def _find_node(nodes: list[dict[str, Any]], node_id: str) -> dict[str, Any] | None:
    for node in nodes:
        if node.get("id") == node_id:
            return node
        found = _find_node(node.get("children") or [], node_id)
        if found:
            return found
    return None


def export_docx(project_id: str):
    """按目录、正文和配图生成 Word。版式用这份标书选中的模板。"""

    from app.figure import options as figure_options
    from app.templates import resolve

    nodes = store.load_outline(project_id)
    if not nodes:
        raise ValueError("还没有目录")
    drafts = {item["id"]: item for item in store.list_drafts(project_id)}
    project = store.get_project(project_id)
    style = resolve(str(project.get("template_id") or ""))
    document = Document()
    font_name = str(style.get("font_name") or "")
    body_size = int(style.get("body_size_pt") or 12)
    heading_sizes = [int(item) for item in style.get("heading_sizes_pt") or []]
    _apply_font(document.styles["Normal"], font_name, body_size)
    _apply_page(document, style, font_name, body_size)
    document.add_heading(str(project.get("name") or "标书"), 0)
    _add_toc(document, font_name, body_size, len(heading_sizes))
    caption = str(figure_options().get("caption_prefix") or "图")
    side = str(project.get("figure_layout") or "") == "side"

    def walk(items: list[dict[str, Any]], depth: int) -> None:
        for node in items:
            level = min(depth, max(1, len(heading_sizes)))
            heading = document.add_heading(str(node.get("title") or ""), level=level)
            size = heading_sizes[level - 1] if level - 1 < len(heading_sizes) else body_size
            for run in heading.runs:
                _set_run_font(run, font_name, size)
            children = node.get("children") or []
            if children:
                walk(children, depth + 1)
                continue
            draft = drafts.get(node.get("id")) or {}
            text = str(draft.get("content") or "").strip() if draft else "这一节还没写。"
            image = _figure_file(project_id, draft)
            if side and image is not None:
                _add_side(document, text, image, draft, style, font_name, body_size, caption)
            else:
                paragraph = document.add_paragraph(text)
                for run in paragraph.runs:
                    _set_run_font(run, font_name, body_size)
                _add_figure(document, image, draft, style, font_name, body_size, caption)

    walk(nodes, 1)
    path = store.export_path(project_id, str(style.get("file_name") or "标书.docx"))
    path.parent.mkdir(parents=True, exist_ok=True)
    document.save(path)
    return path


def _apply_page(document: Document, style: dict[str, Any], font_name: str, body_size: int) -> None:
    section = document.sections[0]
    section.page_width = Mm(int(style.get("page_width_mm") or 210))
    section.page_height = Mm(int(style.get("page_height_mm") or 297))
    margin = Mm(int(style.get("margin_mm") or 25))
    section.left_margin = margin
    section.right_margin = margin
    section.top_margin = margin
    section.bottom_margin = margin
    header = str(style.get("header") or "").strip()
    footer = str(style.get("footer") or "").strip()
    if header:
        section.header.paragraphs[0].text = header
    _add_page_number(section.footer.paragraphs[0], footer, font_name, body_size)
    _mark_fields_dirty(document)


def _add_toc(document: Document, font_name: str, body_size: int, heading_count: int) -> None:
    """在正文前插入目录域。页码等打开 Word 或 WPS 时按标题计算。"""

    from app.catalog import export_style

    options = export_style()
    title = str(options.get("toc_title") or "").strip()
    instruction = str(options.get("toc_instruction") or "")
    if not title or not instruction.strip():
        return
    levels = max(1, heading_count)
    paragraph = document.add_paragraph(title)
    for run in paragraph.runs:
        _set_run_font(run, font_name, body_size)
    field = document.add_paragraph()
    _add_field(
        field,
        fill_prompt(instruction, levels=str(levels)),
        str(options.get("toc_placeholder") or ""),
        font_name,
        body_size,
    )
    document.add_page_break()
    _mark_fields_dirty(document)


def _add_page_number(paragraph, footer: str, font_name: str, body_size: int) -> None:
    """页脚保留模板里的文字，并加上页码，方便和目录对照。"""

    from app.catalog import export_style

    options = export_style()
    template = str(options.get("page_number") or "")
    field = str(options.get("page_field") or "").strip()
    if footer:
        run = paragraph.add_run(footer)
        _set_run_font(run, font_name, body_size)
    if "{{page}}" not in template or not field:
        return
    if footer:
        space = paragraph.add_run(" ")
        _set_run_font(space, font_name, body_size)
    before, after = template.split("{{page}}", 1)
    if before:
        run = paragraph.add_run(before)
        _set_run_font(run, font_name, body_size)
    _add_field(paragraph, f" {field} ", "1", font_name, body_size)
    if after:
        run = paragraph.add_run(after)
        _set_run_font(run, font_name, body_size)


def _add_field(paragraph, instruction: str, placeholder: str, font_name: str, size: int) -> None:
    """插入一个 Word 域。打开文档时由 Word 或 WPS 算出结果。"""

    begin = paragraph.add_run()
    start = OxmlElement("w:fldChar")
    start.set(qn("w:fldCharType"), "begin")
    start.set(qn("w:dirty"), "true")
    begin._r.append(start)

    code = paragraph.add_run()
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = instruction
    code._r.append(instr)

    separate = paragraph.add_run()
    marker = OxmlElement("w:fldChar")
    marker.set(qn("w:fldCharType"), "separate")
    separate._r.append(marker)

    shown = paragraph.add_run(placeholder)
    _set_run_font(shown, font_name, size)

    end = paragraph.add_run()
    finish = OxmlElement("w:fldChar")
    finish.set(qn("w:fldCharType"), "end")
    end._r.append(finish)


def _mark_fields_dirty(document: Document) -> None:
    """标记打开时更新域，目录页码才会算出来。"""

    settings = document.settings.element
    node = settings.find(qn("w:updateFields"))
    if node is None:
        node = OxmlElement("w:updateFields")
        settings.append(node)
    node.set(qn("w:val"), "true")


def _figure_file(project_id: str, draft: dict[str, Any]):
    figure = draft.get("figure") if isinstance(draft.get("figure"), dict) else {}
    name = str(figure.get("file") or "")
    if not name:
        return None
    path = store.figure_path(project_id, str(draft.get("id") or ""))
    return path if path.is_file() else None


def _add_figure(document, image, draft: dict[str, Any], style: dict[str, Any], font_name: str, size: int, caption: str) -> None:
    figure = draft.get("figure") if isinstance(draft.get("figure"), dict) else {}
    if image is not None:
        paragraph = document.add_paragraph()
        run = paragraph.add_run()
        run.add_picture(str(image), width=Cm(int(style.get("image_width_cm") or 14)))
        _caption(document, figure, font_name, size, caption)
        return
    error = str(figure.get("error") or "").strip()
    if error:
        paragraph = document.add_paragraph(error)
        for run in paragraph.runs:
            _set_run_font(run, font_name, size)


def _add_side(document, text: str, image, draft: dict[str, Any], style: dict[str, Any], font_name: str, size: int, caption: str) -> None:
    table = document.add_table(rows=1, cols=2)
    left = table.cell(0, 0).paragraphs[0]
    run = left.add_run(text)
    _set_run_font(run, font_name, size)
    right = table.cell(0, 1).paragraphs[0]
    picture = right.add_run()
    picture.add_picture(str(image), width=Cm(int(style.get("side_image_width_cm") or 6)))
    figure = draft.get("figure") if isinstance(draft.get("figure"), dict) else {}
    _caption(document, figure, font_name, size, caption)


def _caption(document, figure: dict[str, Any], font_name: str, size: int, caption: str) -> None:
    title = str(figure.get("title") or "").strip()
    if not title:
        return
    paragraph = document.add_paragraph(f"{caption} {title}")
    for run in paragraph.runs:
        _set_run_font(run, font_name, size)


def _apply_font(style, font_name: str, size: int) -> None:
    style.font.size = Pt(size)
    if font_name:
        style.font.name = font_name
        rpr = style.element.get_or_add_rPr()
        rfonts = rpr.get_or_add_rFonts()
        rfonts.set(qn("w:eastAsia"), font_name)


def _set_run_font(run, font_name: str, size: int) -> None:
    run.font.size = Pt(size)
    if not font_name:
        return
    run.font.name = font_name
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.get_or_add_rFonts()
    rfonts.set(qn("w:eastAsia"), font_name)


def _begin(project_id: str, key: str) -> None:
    with _lock:
        if project_id in _running:
            raise ValueError("这份标书正在处理，请等它结束或暂停")
        _running.add(project_id)
    project = store.get_project(project_id)
    project[key] = {"status": "running", "message": "", "current": ""}
    store.save_project(project)


def _finish(project_id: str, key: str, status: str, message: str) -> None:
    project = store.get_project(project_id)
    project[key] = {"status": status, "message": message, "current": ""}
    store.save_project(project)


def _end(project_id: str) -> None:
    with _lock:
        _running.discard(project_id)


def interrupt_jobs(project: dict[str, Any]) -> bool:
    """程序重启时，把没写完的目录、事实、正文标成中断。"""

    changed = False
    for key in ("outline_job", "facts_job", "draft_job"):
        job = project.get(key) if isinstance(project.get(key), dict) else None
        if not job or job.get("status") not in ("running", "paused"):
            continue
        if job.get("status") == "paused":
            continue
        job["status"] = "error"
        job["message"] = phrase("interrupted")
        job["current"] = ""
        project[key] = job
        changed = True
    return changed
