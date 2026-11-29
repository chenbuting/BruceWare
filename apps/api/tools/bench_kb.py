"""知识库基准：量取数、关键词、向量、融合、打包、提问准备和自检的耗时。

默认用确定性假向量，只测管道，不调外网；临时 SQLite，不碰本机库。

用法：
    python tools/bench_kb.py
    python tools/bench_kb.py --docs 500 --chunks 40 --iters 5
    python tools/bench_kb.py --live --docs 20 --chunks 10
    python tools/bench_kb.py --json
    python tools/bench_kb.py --out bench.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import re
import statistics
import sys
import tempfile
import time
import zlib
from pathlib import Path

_API_ROOT = Path(__file__).resolve().parents[1]
if str(_API_ROOT) not in sys.path:
    sys.path.insert(0, str(_API_ROOT))

# Windows 控制台默认可能是 GBK，统一按 UTF-8 输出，避免中文表头乱码。
for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8", errors="replace")

from sqlalchemy import select  # noqa: E402

from app.core.ai import can_embed, embed_texts, embedding_profile  # noqa: E402
from app.db.session import connect_database, dispose_database, new_session  # noqa: E402
from app.kb.audit import audit_answer  # noqa: E402
from app.kb.chunk import split_chunks  # noqa: E402
from app.kb.models import KbChunk, KbDocument, KbLibrary  # noqa: E402
from app.kb.retrieval_index import keyword_scores  # noqa: E402
from app.kb.search import score_document  # noqa: E402
from app.kb.vector import hybrid_rank, pack_ask_snippets, score_chunks, supplement_hits  # noqa: E402
import app.kb.router as kbrouter  # noqa: E402
import app.kb.vector as kbvector  # noqa: E402

WORDS = [
    "合同", "金额", "有效期", "质保期", "甲方", "乙方", "设备", "验收", "付款", "发票",
    "项目", "编号", "日期", "地址", "联系人", "电话", "银行", "账号", "税率", "数量",
    "单价", "总价", "交货", "运输", "包装", "保险", "违约", "争议", "仲裁", "盖章",
    "证书", "报告", "附件", "条款", "备注", "规格", "型号", "批次", "仓库", "订单",
]


def fake_vector(text: str, dim: int) -> list[float]:
    """确定性词袋向量。相同词命中同一个维度，方便让查询向量和切片对得上。"""

    vec = [0.0] * dim
    for segment in re.findall(r"[一-鿿]+|[a-z0-9_]+", (text or "").lower()):
        tokens = [segment] if re.fullmatch(r"[a-z0-9_]+", segment) else [
            segment[index : index + 2] for index in range(max(0, len(segment) - 1))
        ]
        for token in tokens:
            if token:
                vec[zlib.crc32(token.encode("utf-8")) % dim] += 1.0
    norm = math.sqrt(sum(item * item for item in vec)) or 1.0
    return [item / norm for item in vec]


def make_text(rng: random.Random, chars: int) -> str:
    parts: list[str] = []
    total = 0
    while total < chars:
        word = rng.choice(WORDS)
        parts.append(word)
        total += len(word) + 1
    return "，".join(parts)[:chars]


def percentile(samples: list[float], point: float) -> float:
    if not samples:
        return 0.0
    index = min(len(samples) - 1, max(0, int(round((len(samples) - 1) * point))))
    return samples[index]


def bench(fn, iters: int, warmup: int) -> dict:
    for _ in range(max(0, warmup)):
        fn()
    samples: list[float] = []
    for _ in range(max(1, iters)):
        started = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - started) * 1000)
    samples.sort()
    return {
        "median_ms": round(statistics.median(samples), 2),
        "p95_ms": round(percentile(samples, 0.95), 2),
        "min_ms": round(samples[0], 2),
        "max_ms": round(samples[-1], 2),
        "samples": len(samples),
    }


def build_dataset(db, docs: int, chunks_per_doc: int, chunk_chars: int, dim: int, live: bool):
    rng = random.Random(42)
    lib = KbLibrary(name="基准库")
    db.add(lib)
    db.flush()

    texts: list[str] = []
    chunk_texts: list[str] = []
    for index in range(docs):
        text = make_text(rng, chunks_per_doc * chunk_chars)
        texts.append(text)
        size = max(1, len(text) // max(1, chunks_per_doc))
        for offset in range(chunks_per_doc):
            chunk_texts.append(text[offset * size : (offset + 1) * size])

    vectors: list[list[float]] = []
    profile = "bench" if not live else embedding_profile()
    if live:
        if not can_embed():
            raise SystemExit("没有配置向量 Key，不能跑 --live")
        if len(chunk_texts) > 2000:
            raise SystemExit(f"--live 只建议小样本：当前 {len(chunk_texts)} 段，超过 2000 段")
        print(f"正在调用真实向量接口：{len(chunk_texts)} 段……", file=sys.stderr)
        vectors = embed_texts(chunk_texts)
        if len(vectors) != len(chunk_texts):
            raise SystemExit("向量条数对不上")
    else:
        vectors = [fake_vector(text, dim) for text in chunk_texts]

    cursor = 0
    for doc_index, text in enumerate(texts):
        size = max(1, len(text) // max(1, chunks_per_doc))
        doc = KbDocument(
            library_id=lib.id,
            title=f"资料{doc_index + 1:03d} {WORDS[doc_index % len(WORDS)]}",
            file_name=f"doc-{doc_index + 1:03d}.txt",
            clean_text=text,
            search_text=text,
            total_chars=len(text),
            index_state="vector_ready",
            chunk_count=chunks_per_doc,
            indexed_chars=sum(len(chunk_texts[cursor + i]) for i in range(chunks_per_doc)),
            tags=f"{WORDS[doc_index % len(WORDS)]} {2025 + doc_index % 3}",
        )
        db.add(doc)
        db.flush()
        for chunk_index in range(chunks_per_doc):
            db.add(
                KbChunk(
                    library_id=lib.id,
                    document_id=doc.id,
                    chunk_index=chunk_index,
                    text=chunk_texts[cursor + chunk_index],
                    embedding=json.dumps(vectors[cursor + chunk_index], ensure_ascii=False),
                    profile=profile,
                )
            )
        cursor += chunks_per_doc
    db.commit()
    return lib, texts, chunk_texts, chunk_texts[0], profile


def main() -> int:
    parser = argparse.ArgumentParser(description="知识库检索/准备基准")
    parser.add_argument("--docs", type=int, default=100, help="资料份数")
    parser.add_argument("--chunks", type=int, default=20, help="每份切片数")
    parser.add_argument("--chunk-chars", type=int, default=400, help="每片字数")
    parser.add_argument("--dim", type=int, default=128, help="假向量维度")
    parser.add_argument("--iters", type=int, default=5, help="每个阶段计时次数")
    parser.add_argument("--warmup", type=int, default=1, help="预热次数")
    parser.add_argument("--live", action="store_true", help="用真实向量接口（小样本，会计费）")
    parser.add_argument("--json", action="store_true", help="只输出 JSON")
    parser.add_argument("--out", default="", help="把结果写到 JSON 文件")
    args = parser.parse_args()

    docs = max(1, args.docs)
    chunks_per_doc = max(1, args.chunks)
    chunk_chars = max(50, args.chunk_chars)
    dim = max(8, args.dim)
    iters = max(1, args.iters)
    warmup = max(0, args.warmup)

    with tempfile.TemporaryDirectory() as folder:
        db_path = Path(folder) / "bench.db"
        connect_database(f"sqlite:///{db_path.as_posix()}")
        db = new_session()
        try:
            lib, texts, chunk_texts, query, profile = build_dataset(
                db, docs, chunks_per_doc, chunk_chars, dim, args.live
            )
            rows = list(db.scalars(select(KbDocument).where(KbDocument.library_id == lib.id)).all())
            doc_ids = {row.id for row in rows}

            if not args.live:
                # 强制本机逐条余弦，不碰 Milvus；用确定性向量，不碰外网。
                kbvector.can_embed = lambda: True
                kbvector.embed_texts = lambda texts, timeout=90: [fake_vector(text, dim) for text in texts]
                kbvector.embedding_profile = lambda: profile
            kbvector.milvus_enabled = lambda: False
            # 不让提问准备触发 LLM 改写；但要让它继续拼提示，所以 has_key 保持 True。
            kbrouter.llm_public = lambda: {"has_key": True}
            kbrouter._rewrite_search = lambda question: question
            if args.live:
                # 查询向量缓存住，避免每次计时都打一次外网；建库时的多段向量已经算好。
                query_vector = embed_texts([query])[0]
                kbvector.embed_texts = lambda texts, timeout=90: [query_vector] if len(texts) == 1 else embed_texts(texts, timeout)

            def list_docs():
                fresh = list(db.scalars(select(KbDocument).where(KbDocument.library_id == lib.id)).all())
                return [kbrouter._doc_dict(row, db) for row in fresh]

            def keyword():
                return [(row, score_document(query, row)) for row in rows]

            def keyword_index():
                # 基准要单独看 FTS 本身，不受 300 份门槛影响。
                return keyword_scores(db, lib.id, query, rows, min_docs=1)

            fts_ok = keyword_scores(db, lib.id, query, rows, min_docs=1) is not None
            kw_scores = keyword_scores(db, lib.id, query, rows)
            chunk_best = score_chunks(db, lib.id, query, doc_ids)
            ranked = hybrid_rank(query, rows, chunk_best, top_k=8, kw_scores=kw_scores)
            ranked_full = pack_ask_snippets(query, ranked)

            def vector():
                return score_chunks(db, lib.id, query, doc_ids)

            def hybrid():
                return hybrid_rank(query, rows, chunk_best, top_k=8, kw_scores=kw_scores)

            def supplement():
                return supplement_hits(query, rows, ranked, chunk_best, kw_scores=kw_scores)

            def pack():
                return pack_ask_snippets(query, ranked)

            body = kbrouter.AskIn(
                question=query[:120] or "合同金额和有效期",
                folder_id=None,
                only_folder=False,
                evidence_mode=None,
                link_enabled=False,
                ask_kind="answer",
                history=[],
                session_id=None,
            )

            def prepare():
                prep, err = kbrouter._prepare_ask(lib.id, body, db)
                if err is not None:
                    raise RuntimeError(getattr(err, "body", err))
                return prep

            citations = [
                {"id": row.id, "title": row.title, "score": 1.0, "images": []}
                for row, _score, _snippet in ranked_full
            ]
            answer = "合同金额为 123 万元，有效期至 2027-08-31。依据：资料1"

            def audit():
                return audit_answer(query, answer, citations, ranked_full)

            def split():
                return split_chunks(texts[0] * 10, size=400, overlap=60, limit=200)

            phases = {
                "列出资料 + 状态": bench(list_docs, iters, warmup),
                "关键词（逐篇）": bench(keyword, iters, warmup),
                "关键词（FTS5）": bench(keyword_index, iters, warmup),
                "向量召回（本机缓存）": bench(vector, iters, warmup),
                "关键词+向量融合": bench(hybrid, iters, warmup),
                "实词补召回": bench(supplement, iters, warmup),
                "证据打包": bench(pack, iters, warmup),
                "提问准备（不含 LLM）": bench(prepare, iters, warmup),
                "回答自检": bench(audit, iters, warmup),
                "切片 4 万字": bench(split, iters, warmup),
            }
            total_chars = sum(len(text) for text in texts)
            db_size = db_path.stat().st_size if db_path.is_file() else 0
            result = {
                "mode": "live" if args.live else "fake",
                "dataset": {
                    "docs": docs,
                    "chunks": docs * chunks_per_doc,
                    "chars": total_chars,
                    "dim": dim,
                    "db_mb": round(db_size / 1024 / 1024, 2),
                    "profile": profile,
                },
                "phases": phases,
                "fts": fts_ok,
                "notes": [
                    "默认假向量只测管道；--live 才调用真实向量接口。",
                    "LLM 改写和生成未计入；这里量的是检索、打包、准备和自检。",
                    "Milvus 在基准里强制关闭，量的是本机路径。",
                    "候选少于 300 份时关键词走逐篇；到了 300 份才走 FTS5。FTS 这一行是强制测的。",
                    "向量走进程内缓存；第一次查询会承担建缓存的时间。",
                ],
            }
        finally:
            db.close()
            dispose_database()

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(payload + "\n", encoding="utf-8")
    if args.json:
        print(payload)
        return 0

    data = result["dataset"]
    print(f"知识库基准（{'真实向量' if args.live else '假向量'}）")
    print(
        f"资料 {data['docs']} 份，切片 {data['chunks']} 段，正文 {data['chars']:,} 字，"
        f"维度 {data['dim']}，临时库 {data['db_mb']} MB，FTS5 {'可用' if result.get('fts') else '不可用'}"
    )
    print()
    print(f"{'阶段':<22}{'中位 ms':>12}{'p95 ms':>12}{'最大 ms':>12}")
    for name, item in result["phases"].items():
        print(f"{name:<22}{item['median_ms']:>12.2f}{item['p95_ms']:>12.2f}{item['max_ms']:>12.2f}")
    print()
    for note in result["notes"]:
        print(f"- {note}")
    if args.out:
        print(f"\n结果已写入：{args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
