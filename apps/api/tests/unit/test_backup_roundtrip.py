"""备份往返。覆盖导入后，清洗正文和索引状态还在。

单独运行：python tests/unit/test_backup_roundtrip.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from sqlalchemy import select  # noqa: E402

from app.db.session import connect_database, dispose_database, new_session  # noqa: E402
from app.kb.backup import dump_kb, insert_kb_merge, insert_kb_replace  # noqa: E402
from app.kb.models import KbChunk, KbDocument, KbLibrary  # noqa: E402


def _fresh():
    folder = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
    path = Path(folder.name) / "bak.db"
    connect_database(f"sqlite:///{path.as_posix()}")
    return folder, new_session()


def _sample(db):
    lib = KbLibrary(name="备份库")
    db.add(lib)
    db.flush()
    doc = KbDocument(
        library_id=lib.id,
        title="合同",
        file_name="a.txt",
        search_text="检索正文",
        clean_text="清洗正文",
        clean_edited=1,
        index_state="vector_ready",
        chunk_count=2,
        indexed_chars=800,
        total_chars=50000,
        original_chars=50000,
    )
    db.add(doc)
    db.flush()
    db.add(
        KbChunk(
            library_id=lib.id,
            document_id=doc.id,
            chunk_index=0,
            text="第一段",
            embedding="QUJDRA==",
        )
    )
    db.commit()
    return dump_kb(db)


def test_replace_keeps_clean_fields():
    """覆盖导入后，清洗正文、手改标记和索引状态还在。"""

    folder, db = _fresh()
    try:
        payload = _sample(db)
        insert_kb_replace(db, payload)
        db.flush()
        doc = db.scalars(select(KbDocument)).one()
        chunk = db.scalars(select(KbChunk)).one()
        assert doc.title == "合同"
        assert doc.search_text == "检索正文"
        assert chunk.embedding == "QUJDRA=="
        assert doc.clean_text == "清洗正文"
        assert int(doc.clean_edited or 0) == 1
        assert doc.index_state == "vector_ready"
        assert int(doc.chunk_count or 0) == 2
        assert int(doc.indexed_chars or 0) == 800
        assert int(doc.total_chars or 0) == 50000
        assert int(doc.original_chars or 0) == 50000
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


def test_merge_also_brings_chunks():
    """合并导入会把切片加到新资料上。"""

    folder, db = _fresh()
    try:
        payload = _sample(db)
    finally:
        db.close()
        dispose_database()
        folder.cleanup()

    other, db = _fresh()
    try:
        insert_kb_merge(db, payload)
        db.flush()
        doc = db.scalars(select(KbDocument)).one()
        chunk = db.scalars(select(KbChunk)).one()
        assert chunk.text == "第一段"
        assert chunk.embedding == "QUJDRA=="
        assert doc.clean_text == "清洗正文"
        assert doc.index_state == "vector_ready"
    finally:
        db.close()
        dispose_database()
        other.cleanup()


def _main() -> int:
    failures = 0
    for name, func in sorted(globals().items()):
        if not name.startswith("test_") or not callable(func):
            continue
        try:
            func()
            print(f"ok   {name}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL {name}: {exc}")
        except Exception as exc:  # noqa: BLE001
            failures += 1
            print(f"FAIL {name}: {type(exc).__name__}: {exc}")
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
