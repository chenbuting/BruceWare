"""知识库表：库、文件夹、文档。后期字段先占位。"""

from datetime import datetime

from sqlalchemy import Column, DateTime, Integer, String, Text

from app.db.session import Base


class KbLibrary(Base):
    """一个知识库。"""

    __tablename__ = "kb_libraries"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(120), nullable=False)
    description = Column(String(500), nullable=False, default="")
    policy_json = Column(Text, nullable=False, default="")
    extra = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class KbFolder(Base):
    """库内文件夹。parent_id 空表示库根下。"""

    __tablename__ = "kb_folders"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    parent_id = Column(Integer, nullable=True)
    name = Column(String(200), nullable=False)


class KbDocument(Base):
    """库内一份资料。"""

    __tablename__ = "kb_documents"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    folder_id = Column(Integer, nullable=True, index=True)
    title = Column(String(255), nullable=False, default="")
    file_name = Column(String(255), nullable=False, default="")
    rel_path = Column(String(500), nullable=False, default="")
    source = Column(String(20), nullable=False, default="upload")
    tags = Column(String(500), nullable=False, default="")
    file_hash = Column(String(64), nullable=False, default="")
    parse_status = Column(String(20), nullable=False, default="ready")
    kind = Column(String(20), nullable=False, default="other")
    evidence_level = Column(String(20), nullable=False, default="须出处")
    files_ref = Column(Text, nullable=False, default="")
    wiki_json = Column(Text, nullable=False, default="")
    embedding_profile = Column(String(150), nullable=False, default="")
    vector_stamp = Column(String(40), nullable=False, default="")
    extra = Column(Text, nullable=False, default="")
    search_text = Column(Text, nullable=False, default="")
    # 清洗后的正文。旧资料可能为空，空时继续用 search_text。
    clean_text = Column(Text, nullable=False, default="")
    # 1 表示用户手改过 clean_text，自动清洗不得覆盖
    clean_edited = Column(Integer, nullable=False, default=0)
    # 显式索引状态：text_ready / chunk_ready / vector_ready / stale_vector / failed
    index_state = Column(String(20), nullable=False, default="")
    index_error = Column(String(200), nullable=False, default="")
    chunk_count = Column(Integer, nullable=False, default=0)
    indexed_chars = Column(Integer, nullable=False, default=0)
    total_chars = Column(Integer, nullable=False, default=0)
    # 截断和收空白之前的字数。0 表示还没量过，页面不显示。
    original_chars = Column(Integer, nullable=False, default=0)
    # 1 表示停用：提问跳过，原件和向量仍留着
    disabled = Column(Integer, nullable=False, default=0)
    # 表格格子 JSON。抽失败就空着，回答仍用 search_text
    sheet_json = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class KbChunk(Base):
    """一份资料切出来的一段，用来做向量检索。"""

    __tablename__ = "kb_chunks"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    chunk_index = Column(Integer, nullable=False, default=0)
    text = Column(Text, nullable=False, default="")
    embedding = Column(Text, nullable=False, default="")
    profile = Column(String(150), nullable=False, default="")
    edited = Column(Integer, nullable=False, default=0)


class KbAsset(Base):
    """从资料里抽出的一张图。识图以后再加字。"""

    __tablename__ = "kb_assets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    rel_path = Column(String(500), nullable=False, default="")
    page = Column(Integer, nullable=False, default=0)
    sort_order = Column(Integer, nullable=False, default=0)
    alt_text = Column(String(200), nullable=False, default="")
    ocr_text = Column(Text, nullable=False, default="")


class KbSession(Base):
    """对着一个库的一段留下的对话。"""

    __tablename__ = "kb_sessions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    title = Column(String(120), nullable=False, default="新对话")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
    updated_at = Column(DateTime, nullable=False, default=datetime.utcnow)


class KbMindNode(Base):
    """图谱上的一个实体或事件。"""

    __tablename__ = "kb_mind_nodes"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(20), nullable=False, default="entity")
    name = Column(String(200), nullable=False, default="")
    # 同一个对象的其他叫法。图上仍是一个点。
    also_names = Column(Text, nullable=False, default="")


class KbMindEdge(Base):
    """两个节点之间的一条关系。"""

    __tablename__ = "kb_mind_edges"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    src_id = Column(Integer, nullable=False, index=True)
    dst_id = Column(Integer, nullable=False, index=True)
    relation = Column(String(80), nullable=False, default="")
    inferred = Column(Integer, nullable=False, default=0)


class KbMindEvidence(Base):
    """节点或关系用到的原句。没有原句的记录不会留下。"""

    __tablename__ = "kb_mind_evidence"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    node_id = Column(Integer, nullable=True, index=True)
    edge_id = Column(Integer, nullable=True, index=True)
    quote = Column(Text, nullable=False, default="")
    # 这段正文的标记。没变的段不再重跑，只重做变过的段。
    passage_key = Column(String(40), nullable=False, default="")


class KbMindMedia(Base):
    """音视频转写。只给深度目录用，不写进原来的检索正文。"""

    __tablename__ = "kb_mind_media"

    id = Column(Integer, primary_key=True, autoincrement=True)
    library_id = Column(Integer, nullable=False, index=True)
    document_id = Column(Integer, nullable=False, index=True)
    file_hash = Column(String(64), nullable=False, default="")
    transcript = Column(Text, nullable=False, default="")


class KbSessionTurn(Base):
    """一段对话里的一问一答。"""

    __tablename__ = "kb_session_turns"

    id = Column(Integer, primary_key=True, autoincrement=True)
    session_id = Column(Integer, nullable=False, index=True)
    question = Column(Text, nullable=False, default="")
    answer = Column(Text, nullable=False, default="")
    result_json = Column(Text, nullable=False, default="")
    created_at = Column(DateTime, nullable=False, default=datetime.utcnow)
