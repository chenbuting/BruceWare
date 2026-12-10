"""用固定问句看检索排序。改检索前后各跑一次，对比谁排第一。

用法：
    python tools/kb_rank_check.py              # 表格
    python tools/kb_rank_check.py --json       # 机器可读，便于前后 diff
    python tools/kb_rank_check.py --save base.json   # 存基线
    python tools/kb_rank_check.py --diff base.json   # 和基线比

只跑关键词那一路，不需要 AI Key，不联网，临时库。
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy import select  # noqa: E402

from app.db.session import connect_database, dispose_database, new_session  # noqa: E402
from app.kb.models import KbDocument, KbLibrary  # noqa: E402
from app.kb.retrieval_index import keyword_scores, rebuild_library_fts  # noqa: E402
from app.kb.search import score_document  # noqa: E402
from tools.kb_cases import CASES, DOCS  # noqa: E402


def build(db_path: Path):
    connect_database(f"sqlite:///{db_path.as_posix()}")
    db = new_session()
    lib = KbLibrary(name="排序固定问句", description="", policy_json="", extra="")
    db.add(lib)
    db.commit()
    db.refresh(lib)
    for doc_id, title, rel, text in DOCS:
        db.add(
            KbDocument(
                id=doc_id,
                library_id=lib.id,
                folder_id=None,
                title=title,
                file_name=Path(rel).name,
                rel_path=rel,
                search_text=text,
                clean_text=text,
                index_state="vector_ready",
                total_chars=len(text),
            )
        )
    db.commit()
    rebuild_library_fts(db, lib.id)
    return db, lib


def rank_per_doc(db, lib, rows, question):
    scored = sorted(((row, score_document(question, row)) for row in rows), key=lambda x: -x[1])
    return scored


def rank_fts(db, lib, rows, question):
    scores = keyword_scores(db, lib.id, question, rows, min_docs=1) or {}
    scored = sorted(((row, scores.get(row.id, 0.0)) for row in rows), key=lambda x: -x[1])
    return scored


def _top_ids(scored, count: int = 5) -> list[int]:
    """前几名的资料 id。不够 5 份就有几份记几份。"""

    return [row.id for row, _score in scored[:count]]


def _print_top5(label: str, item: dict, prev: dict, key: str, titles: dict[int, str]) -> int:
    """旧基线没有前五名时跳过，避免第一次对比报错。打印用资料名。"""

    if key not in prev or prev[key] == item[key]:
        return 0
    old = "、".join(titles.get(doc_id, str(doc_id)) for doc_id in prev[key])
    new = "、".join(titles.get(doc_id, str(doc_id)) for doc_id in item[key])
    print(f"  {label} {item['q'][:18]:<20} {old} -> {new}")
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--live", action="store_true", help="连真实向量接口，顺带看向量那一路和 RRF 的名次")
    ap.add_argument("--save")
    ap.add_argument("--diff")
    args = ap.parse_args()

    # Windows 上数据库文件关掉前删不掉，清理失败不能挡住后面的存基线。
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        db, lib = build(Path(tmp) / "kb.db")
        try:
            rows = list(db.scalars(select(KbDocument).where(KbDocument.library_id == lib.id)).all())
            out = []
            for question, expect, note in CASES:
                per = rank_per_doc(db, lib, rows, question)
                fts = rank_fts(db, lib, rows, question)
                out.append(
                    {
                        "q": question,
                        "expect": expect,
                        "note": note,
                        "per_doc_top": per[0][0].id,
                        "per_doc_top5": _top_ids(per),
                        "per_doc_hit": per[0][0].id == expect,
                        "per_doc_gap": round(per[0][1] - per[1][1], 4) if len(per) > 1 else 0.0,
                        "fts_top": fts[0][0].id,
                        "fts_top5": _top_ids(fts),
                        "fts_hit": fts[0][0].id == expect,
                        "fts_gap": round(fts[0][1] - fts[1][1], 4) if len(fts) > 1 else 0.0,
                    }
                )
        finally:
            db.close()
            dispose_database()

    if args.save:
        Path(args.save).write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"已存基线 {args.save}")

    if args.live:
        try:
            from app.kb.chunk import split_chunks
            from app.kb.vector import can_embed, cosine, embed_texts
        except Exception as exc:  # noqa: BLE001
            print(f"向量那一路起不来：{exc}")
            return 2
        if not can_embed():
            print("没有配向量 Key，--live 不可用。先在设置里填向量接口再来。")
            return 2
        print("\n=== 向量那一路（会调用真实向量接口）===")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            db, lib = build(Path(tmp) / "kb.db")
            try:
                rows = list(db.scalars(select(KbDocument).where(KbDocument.library_id == lib.id)).all())
                doc_vecs = {}
                for _did, _title, _rel, body in DOCS:
                    parts = split_chunks(body, size=400, overlap=60, limit=0)
                    doc_vecs[_did] = embed_texts(parts)
                print("三种融合各排第一（关键词用真 BM25，按第一名归一成 0~1）")
                print(f"{'问句':<26}{'关键词':<12}{'向量':<12}{'取最高分':<12}{'加权和':<12}{'RRF':<12}")
                hit = {"max": 0, "sum": 0, "rrf": 0}
                kept = {"max": [], "sum": [], "rrf": []}
                for question, expect, _note in CASES:
                    qv = embed_texts([question])[0]
                    vec_best = {d: (max(cosine(qv, v) for v in vs) if vs else 0.0) for d, vs in doc_vecs.items()}
                    kw = rank_fts(db, lib, rows, question)
                    # 归一：raw = -bm25，除以最高分，第一名 1.0
                    raws = {row.id: -s for row, s in kw if s < 0}
                    top = max(raws.values()) if raws else 0.0
                    kw_norm = {d: (v / top if top > 0 else 0.0) for d, v in raws.items()}
                    kw_rank = {row.id: i for i, (row, _s) in enumerate(kw)}
                    vec_order = sorted(vec_best, key=lambda d: -vec_best[d])
                    vec_rank = {d: i for i, d in enumerate(vec_order)}
                    fused = {
                        "max": {d: max(kw_norm.get(d, 0.0), vec_best.get(d, 0.0)) for d in vec_best},
                        "sum": {d: 0.5 * kw_norm.get(d, 0.0) + 0.5 * vec_best.get(d, 0.0) for d in vec_best},
                        "rrf": {d: 1 / (60 + kw_rank.get(d, 999)) + 1 / (60 + vec_rank.get(d, 999)) for d in vec_best},
                    }
                    hear = {}
                    for name, scores in fused.items():
                        order = sorted(scores, key=lambda d: -scores[d])
                        hear[name] = order[0]
                        hit[name] += order[0] == expect
                        kept[name].append(sum(1 for d in order if scores[d] >= scores[order[0]] * 0.5))
                    print(f"{question:<26}{titles[kw[0][0].id]:<12}{titles[vec_order[0]]:<12}"
                          f"{titles[hear['max']]:<12}{titles[hear['sum']]:<12}{titles[hear['rrf']]:<12}")
                n = len(CASES)
                print(f"\n命中：取最高分 {hit['max']}/{n}   加权和 {hit['sum']}/{n}   RRF {hit['rrf']}/{n}")
                print("留下份数（分数不低于第一名一半的）："
                      + "  ".join(f"{k} {sum(v) / len(v):.1f}" for k, v in kept.items()))
            finally:
                db.close()
                dispose_database()

    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=1))
        return 0

    titles = {doc_id: title for doc_id, title, _rel, _t in DOCS}
    print(f"{'问句':<30}{'算对的':<12}{'逐篇第一':<20}{'全文第一':<20}  结论")
    per_ok = fts_ok = 0
    for item in out:
        per_ok += item["per_doc_hit"]
        fts_ok += item["fts_hit"]
        mark = ""
        if not item["per_doc_hit"] and item["fts_hit"]:
            mark = "全文修正"
        elif item["per_doc_hit"] and not item["fts_hit"]:
            mark = "全文变差 <<<"
        elif not item["per_doc_hit"]:
            mark = "两路都错"
        print(
            f"{item['q']:<30}{titles[item['expect']]:<12}"
            f"{titles[item['per_doc_top']]:<20}{titles[item['fts_top']]:<20}  {mark}"
        )
    print(f"\n逐篇命中 {per_ok}/{len(out)}    全文命中 {fts_ok}/{len(out)}")

    if args.diff:
        base = json.loads(Path(args.diff).read_text(encoding="utf-8"))
        old = {item["q"]: item for item in base}
        print("\n和基线的差异：")
        changed = 0
        for item in out:
            prev = old.get(item["q"])
            if not prev:
                continue
            if prev["per_doc_top"] != item["per_doc_top"]:
                changed += 1
                print(
                    f"  逐篇 {item['q'][:22]:<24} {titles[prev['per_doc_top']]} -> {titles[item['per_doc_top']]}"
                    f"  {'对了' if item['per_doc_hit'] else '错了'}"
                )
            if "fts_top" in prev and prev["fts_top"] != item["fts_top"]:
                changed += 1
                print(
                    f"  全文 {item['q'][:22]:<24} {titles[prev['fts_top']]} -> {titles[item['fts_top']]}"
                    f"  {'对了' if item['fts_hit'] else '错了'}"
                )
            changed += _print_top5("逐篇前五", item, prev, "per_doc_top5", titles)
            changed += _print_top5("全文前五", item, prev, "fts_top5", titles)
        if not changed:
            print("  排序没有变化")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
