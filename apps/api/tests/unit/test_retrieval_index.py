"""检索索引测试：FTS5 关键词和进程内向量缓存。

单独运行：python tests/unit/test_retrieval_index.py
pytest 运行：python -m pytest tests/unit/test_retrieval_index.py -q
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[2]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

from app.db.session import connect_database, dispose_database, get_engine, new_session  # noqa: E402
from app.kb import vector_cache  # noqa: E402
from app.kb.models import KbChunk, KbDocument, KbLibrary  # noqa: E402
from app.kb.retrieval_index import (  # noqa: E402
    active_fts_aligned,
    keyword_scores,
    rebuild_library_fts,
    sync_document_fts,
)
from app.data.tables import list_table_names  # noqa: E402


def _fresh():
    folder = tempfile.TemporaryDirectory()
    path = Path(folder.name) / "idx.db"
    connect_database(f"sqlite:///{path.as_posix()}")
    db = new_session()
    return folder, db


def test_fts_keyword_scores():
    folder, db = _fresh()
    try:
        lib = KbLibrary(name="L")
        db.add(lib)
        db.flush()
        doc = KbDocument(
            library_id=lib.id,
            title="合同金额",
            file_name="a.txt",
            search_text="合同金额 123 万元，有效期至 2027-08-31。",
            clean_text="合同金额 123 万元，有效期至 2027-08-31。",
            index_state="vector_ready",
        )
        db.add(doc)
        db.commit()
        sync_document_fts(db, doc)
        db.commit()
        skipped = keyword_scores(db, lib.id, "合同金额", [doc])
        assert skipped is None
        scores = keyword_scores(db, lib.id, "合同金额", [doc], min_docs=1)
        assert scores is not None
        assert scores.get(doc.id, 0) > 0
        assert "kb_docs_fts" not in list_table_names(get_engine())
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


def test_fts_rebuilds_when_missing():
    folder, db = _fresh()
    try:
        lib = KbLibrary(name="L")
        db.add(lib)
        db.flush()
        first = KbDocument(
            library_id=lib.id,
            title="第一份",
            file_name="a.txt",
            search_text="质保期为 12 个月。",
            clean_text="质保期为 12 个月。",
            index_state="vector_ready",
        )
        db.add(first)
        db.commit()
        sync_document_fts(db, first)
        db.commit()
        second = KbDocument(
            library_id=lib.id,
            title="第二份",
            file_name="b.txt",
            search_text="验收标准是合同金额。",
            clean_text="验收标准是合同金额。",
            index_state="vector_ready",
        )
        db.add(second)
        db.commit()
        # 提问发现索引不齐时不补建，退回逐篇。点索引才会整库补上。
        skipped = keyword_scores(db, lib.id, "合同金额", [first, second], min_docs=1)
        assert skipped is None
        assert rebuild_library_fts(db, lib.id)
        scores = keyword_scores(db, lib.id, "合同金额", [first, second], min_docs=1)
        assert scores is not None
        assert scores.get(second.id, 0) > 0
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


def test_active_fts_aligned_ignores_disabled():
    """未停用的资料都在索引里才算齐。停用的不算进去。"""

    folder, db = _fresh()
    try:
        lib = KbLibrary(name="L")
        db.add(lib)
        db.flush()
        first = KbDocument(
            library_id=lib.id,
            title="第一份",
            file_name="a.txt",
            search_text="质保期为 12 个月。",
            clean_text="质保期为 12 个月。",
            index_state="vector_ready",
        )
        second = KbDocument(
            library_id=lib.id,
            title="第二份",
            file_name="b.txt",
            search_text="验收标准是合同金额。",
            clean_text="验收标准是合同金额。",
            index_state="vector_ready",
        )
        db.add_all([first, second])
        db.commit()
        sync_document_fts(db, first)
        db.commit()
        assert active_fts_aligned(db, lib.id) is False
        assert rebuild_library_fts(db, lib.id)
        assert active_fts_aligned(db, lib.id) is True
        second.disabled = 1
        db.commit()
        assert active_fts_aligned(db, lib.id) is True
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


def test_vector_cache_hit_and_invalidate():
    folder, db = _fresh()
    try:
        lib = KbLibrary(name="L")
        db.add(lib)
        db.flush()
        doc = KbDocument(library_id=lib.id, title="A", file_name="a.txt", index_state="vector_ready")
        db.add(doc)
        db.flush()
        db.add_all(
            [
                KbChunk(
                    library_id=lib.id,
                    document_id=doc.id,
                    chunk_index=0,
                    text="第一段",
                    embedding=json.dumps([1.0, 0.0]),
                    profile="bench",
                ),
                KbChunk(
                    library_id=lib.id,
                    document_id=doc.id,
                    chunk_index=1,
                    text="第二段",
                    embedding=json.dumps([0.0, 1.0]),
                    profile="bench",
                ),
            ]
        )
        db.commit()
        found = vector_cache.search(db, lib.id, "bench", [1.0, 0.0], {doc.id})
        best = max(found, key=lambda item: item[2])
        assert best[1] == 0
        assert best[2] == 1.0
        assert vector_cache.cache_info()["keys"] == 1
        vector_cache.invalidate()
        assert vector_cache.cache_info()["keys"] == 0
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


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
    print(f"\n{failures} failure(s)")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(_main())
