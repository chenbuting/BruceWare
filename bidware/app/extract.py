"""从招标文件里抽出纯文字。能抽哪些格式由配置决定。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path

from app.config import app_config


class ExtractError(ValueError):
    """这个文件抽不出正文。"""


def allowed_suffixes() -> list[str]:
    cfg = app_config()
    found: list[str] = []
    for key in ("text_suffixes", "docx_suffixes", "pdf_suffixes"):
        for item in cfg.get(key) or []:
            suffix = str(item).lower()
            if suffix and suffix not in found:
                found.append(suffix)
    return found


def extract_text(file_name: str, data: bytes) -> str:
    """按后缀抽正文。超长时按配置截断。"""

    suffix = Path(file_name or "").suffix.lower()
    cfg = app_config()
    if suffix in set(cfg.get("text_suffixes") or []):
        text = _decode_text(data)
    elif suffix in set(cfg.get("docx_suffixes") or []):
        text = _from_docx(data)
    elif suffix in set(cfg.get("pdf_suffixes") or []):
        text = _from_pdf(data, int(cfg.get("max_pdf_pages") or 0))
    else:
        raise ExtractError("这个格式还不能解析")
    limit = int(cfg.get("max_text_chars") or 0)
    text = text.replace("\x00", "").strip()
    if limit > 0 and len(text) > limit:
        text = text[:limit]
    return text


def _decode_text(data: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ExtractError("文字编码认不出来")


def _from_docx(data: bytes) -> str:
    from docx import Document

    doc = Document(BytesIO(data))
    parts = [p.text.strip() for p in doc.paragraphs if p.text and p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n".join(parts)


def _from_pdf(data: bytes, max_pages: int) -> str:
    from pypdf import PdfReader

    reader = PdfReader(BytesIO(data))
    pages = reader.pages
    if max_pages > 0:
        pages = pages[:max_pages]
    return "\n".join((page.extract_text() or "") for page in pages)
