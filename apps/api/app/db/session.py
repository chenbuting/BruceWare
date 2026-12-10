"""按配置连接本地或远程库，支持运行中切换。"""

import gc
import os
import time
from collections.abc import Generator

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, declarative_base, sessionmaker

from app.core.config import get_settings
from app.core.local_settings import get_effective_database_url

Base = declarative_base()


class _Db:
    engine: Engine | None = None
    SessionLocal: sessionmaker | None = None
    url: str = ""


def _engine_kwargs(url: str) -> dict:
    kwargs: dict = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_recycle"] = 3600
    return kwargs


def dispose_database() -> None:
    """先断开，才能搬本地库文件。"""

    if _Db.engine is not None:
        _Db.engine.dispose()
        _Db.engine = None
        _Db.SessionLocal = None
        _Db.url = ""
    gc.collect()
    if os.name == "nt":
        time.sleep(0.3)


def connect_database(url: str) -> None:
    """换到新连接，并按模型建表。"""

    if _Db.engine is not None:
        _Db.engine.dispose()
    _Db.url = url
    _Db.engine = create_engine(url, **_engine_kwargs(url))
    _Db.SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_Db.engine)
    _import_model_modules()

    Base.metadata.create_all(bind=_Db.engine)
    _ensure_resume_columns(_Db.engine)
    _ensure_portal_columns(_Db.engine)
    _ensure_kb_columns(_Db.engine)
    _ensure_kb_asset_columns(_Db.engine)
    _ensure_kb_chunk_columns(_Db.engine)
    _ensure_kb_mind_columns(_Db.engine)
    _ensure_drive_columns(_Db.engine)
    _backfill_kb_index_state(_Db.engine)


def _import_model_modules() -> None:
    """把各模块的 models 挂上，新模块加了表就会进库。"""

    import importlib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    for child in sorted(root.iterdir()):
        if not child.is_dir() or not (child / "models.py").is_file():
            continue
        importlib.import_module(f"app.{child.name}.models")


def _ensure_resume_columns(engine: Engine) -> None:
    """旧库补上简历自我介绍字段，避免只建新表不改旧表。"""

    inspector = inspect(engine)
    if "resume_docs" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("resume_docs")}
    if "intro" in cols:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE resume_docs ADD COLUMN intro TEXT DEFAULT ''"))


def _ensure_portal_columns(engine: Engine) -> None:
    """旧库补上入口分类字段。"""

    inspector = inspect(engine)
    if "portal_links" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("portal_links")}
    if "category" in cols:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE portal_links ADD COLUMN category VARCHAR(80) DEFAULT ''"))


def _ensure_kb_columns(engine: Engine) -> None:
    """旧库补上知识库检索正文和向量核对戳。"""

    inspector = inspect(engine)
    if "kb_documents" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("kb_documents")}
    additions = {
        "search_text": "TEXT DEFAULT ''",
        "vector_stamp": "VARCHAR(40) DEFAULT ''",
        "disabled": "INTEGER DEFAULT 0",
        "sheet_json": "TEXT DEFAULT ''",
        "clean_text": "TEXT DEFAULT ''",
        "clean_edited": "INTEGER DEFAULT 0",
        "index_state": "VARCHAR(20) DEFAULT ''",
        "index_error": "VARCHAR(200) DEFAULT ''",
        "chunk_count": "INTEGER DEFAULT 0",
        "indexed_chars": "INTEGER DEFAULT 0",
        "total_chars": "INTEGER DEFAULT 0",
        "original_chars": "INTEGER DEFAULT 0",
    }
    with engine.begin() as conn:
        for name, ddl in additions.items():
            if name not in cols:
                conn.execute(text(f"ALTER TABLE kb_documents ADD COLUMN {name} {ddl}"))


def _backfill_kb_index_state(engine: Engine) -> None:
    """旧库补索引状态。只处理 index_state 为空的资料，跑过一次就不再动。"""

    inspector = inspect(engine)
    if "kb_documents" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("kb_documents")}
    if "index_state" not in cols:
        return
    length_fn = "char_length" if engine.dialect.name == "postgresql" else "LENGTH"
    with engine.begin() as conn:
        pending = conn.execute(
            text("SELECT id FROM kb_documents WHERE index_state IS NULL OR index_state = ''")
        ).fetchall()
        if not pending:
            return
        grouped = {
            int(item[0]): (int(item[1] or 0), int(item[2] or 0), int(item[3] or 0))
            for item in conn.execute(
                text(
                    "SELECT document_id, COUNT(*), "
                    "SUM(CASE WHEN embedding IS NULL OR embedding = '' OR embedding = '[]' THEN 1 ELSE 0 END), "
                    f"SUM({length_fn}(COALESCE(text, ''))) "
                    "FROM kb_chunks GROUP BY document_id"
                )
            ).fetchall()
        }
        for (doc_id,) in pending:
            count, no_vec, chars = grouped.get(int(doc_id), (0, 0, 0))
            if count == 0:
                state = "text_ready"
            elif no_vec:
                state = "chunk_ready"
            else:
                state = "vector_ready"
            conn.execute(
                text(
                    "UPDATE kb_documents SET index_state = :state, chunk_count = :count, "
                    f"indexed_chars = :chars, total_chars = {length_fn}(COALESCE(search_text, '')) "
                    "WHERE id = :id"
                ),
                {"state": state, "count": count, "chars": chars, "id": int(doc_id)},
            )


def _ensure_kb_asset_columns(engine: Engine) -> None:
    """旧库补上抽出图的识图正文。"""

    inspector = inspect(engine)
    if "kb_assets" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("kb_assets")}
    if "ocr_text" in cols:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE kb_assets ADD COLUMN ocr_text TEXT DEFAULT ''"))


def _ensure_kb_chunk_columns(engine: Engine) -> None:
    """旧库补上切片是否人工改过。"""

    inspector = inspect(engine)
    if "kb_chunks" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("kb_chunks")}
    if "edited" in cols:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE kb_chunks ADD COLUMN edited INTEGER DEFAULT 0"))


def _ensure_kb_mind_columns(engine: Engine) -> None:
    """旧库补上段落标记，以及同一个对象的其他叫法。没有表就等建表。"""

    inspector = inspect(engine)
    names = set(inspector.get_table_names())
    if "kb_mind_evidence" in names:
        cols = {item["name"] for item in inspector.get_columns("kb_mind_evidence")}
        if "passage_key" not in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE kb_mind_evidence ADD COLUMN passage_key VARCHAR(40) DEFAULT ''"))
    if "kb_mind_nodes" in names:
        node_cols = {item["name"] for item in inspector.get_columns("kb_mind_nodes")}
        if "also_names" not in node_cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE kb_mind_nodes ADD COLUMN also_names TEXT DEFAULT ''"))


def _ensure_drive_columns(engine: Engine) -> None:
    """旧库给订单补上分享有效期。"""

    inspector = inspect(engine)
    if "drive_orders" not in inspector.get_table_names():
        return
    cols = {item["name"] for item in inspector.get_columns("drive_orders")}
    if "period_days" in cols:
        return
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE drive_orders ADD COLUMN period_days INTEGER DEFAULT 7"))


def try_connect(url: str) -> tuple[bool, str]:
    """只探测，不切换当前连接。"""

    engine = create_engine(url, **_engine_kwargs(url))
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, ""
    except Exception as exc:
        return False, str(exc)
    finally:
        engine.dispose()


def init_database() -> None:
    settings = get_settings()
    connect_database(get_effective_database_url(settings.database_url, settings.repo_root))


def get_database_url() -> str:
    return _Db.url


def get_engine() -> Engine:
    if _Db.engine is None:
        init_database()
    assert _Db.engine is not None
    return _Db.engine


def new_session() -> Session:
    """自己开关的会话，给后台任务用。"""

    if _Db.SessionLocal is None:
        init_database()
    assert _Db.SessionLocal is not None
    return _Db.SessionLocal()


def get_db() -> Generator[Session, None, None]:
    """提供一次数据库会话。"""

    db = new_session()
    try:
        yield db
    finally:
        db.close()


def ping_database() -> tuple[bool, str]:
    """探测当前库是否通。"""

    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return True, ""
    except Exception as exc:
        return False, str(exc)


# 兼容旧引用
engine = None
