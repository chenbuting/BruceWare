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
from app.kb.vector import supplement_hits  # noqa: E402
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


def test_fts_scores_stay_close():
    """长资料和短资料都命中时，分差保持 0.03，断崖不会只留一份。"""

    folder, db = _fresh()
    try:
        lib = KbLibrary(name="L")
        db.add(lib)
        db.flush()
        long_doc = KbDocument(
            library_id=lib.id,
            title="一些业绩合同",
            file_name="a.docx",
            search_text="履约保证金 " * 800 + "市政道路合同",
            clean_text="履约保证金",
            index_state="vector_ready",
        )
        short_doc = KbDocument(
            library_id=lib.id,
            title="资质文件",
            file_name="b.docx",
            search_text="营业执照 人员 设备",
            clean_text="营业执照 人员 设备",
            index_state="vector_ready",
        )
        db.add_all([long_doc, short_doc])
        db.commit()
        assert rebuild_library_fts(db, lib.id)
        scores = keyword_scores(
            db,
            lib.id,
            "履约保证金和营业执照",
            [long_doc, short_doc],
            min_docs=1,
        )
        assert scores is not None
        assert long_doc.id in scores and short_doc.id in scores
        got = sorted(scores.values(), reverse=True)
        assert got[0] == 1.0
        assert round(got[0] - got[1], 2) == 0.03
    finally:
        db.close()
        dispose_database()
        folder.cleanup()


def test_supplement_separates_empty_scores():
    """空字典表示全文索引跑过但没中。None 才退回逐篇。底分 0.2 仍在。"""

    class Row:
        def __init__(self, doc_id: int, text: str):
            self.id = doc_id
            self.title = ""
            self.file_name = "a.txt"
            self.tags = ""
            self.search_text = text

    question = "硬盘容量"
    ranked_row = Row(1, "员工考勤")
    extra = Row(2, "服务器硬盘容量是三十太字节")
    ranked = [(ranked_row, 0.5, [])]
    rows = [ranked_row, extra]

    missed = supplement_hits(question, rows, ranked, {}, kw_scores=None)
    assert missed[-1][0].id == 2
    assert missed[-1][1] > 0.2

    empty = supplement_hits(question, rows, ranked, {}, kw_scores={})
    assert empty[-1][0].id == 2
    assert empty[-1][1] == 0.2

    given = supplement_hits(question, rows, ranked, {}, kw_scores={2: 0.85})
    assert given[-1][1] == 0.85

    missing = supplement_hits(question, rows, ranked, {}, kw_scores={99: 0.9})
    assert missing[-1][0].id == 2
    assert missing[-1][1] == 0.2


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
