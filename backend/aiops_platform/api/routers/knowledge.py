"""Stage 4 知识库 API：导入 / 检索 / 删除 / 列表。

向量存储与嵌入器通过 FastAPI 依赖注入（api.deps），测试可 override 为内存实现，
线上默认走 Qdrant + 本地 bge（NFR-1 / FR-13）。
"""
import hashlib

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.enums import ErrorCategory
from ...core.errors import PlatformError
from ...db.models_knowledge import KnowledgeDocument
from ...db.session import get_db
from ...modules.knowledge import Embedder, VectorStore, build_chunks, normalize_text
from ...modules.knowledge.types import EmbeddedChunk
from ..deps import get_knowledge_embedder, get_knowledge_store
from ..schemas import (
    KnowledgeDocumentCreate,
    KnowledgeDocumentListOut,
    KnowledgeDocumentOut,
    KnowledgeSearchHit,
    KnowledgeSearchOut,
)

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def _doc_or_404(db: Session, doc_id: str) -> KnowledgeDocument:
    doc = db.get(KnowledgeDocument, doc_id)
    if doc is None:
        raise PlatformError(
            "KNOWLEDGE_DOC_NOT_FOUND",
            f"知识文档不存在: {doc_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return doc


@router.post("/documents", status_code=201, response_model=KnowledgeDocumentOut)
def create_document(
    req: KnowledgeDocumentCreate,
    db: Session = Depends(get_db),
    store: VectorStore = Depends(get_knowledge_store),
    embedder: Embedder = Depends(get_knowledge_embedder),
):
    """导入知识文档：解析 → 切分 → 向量化 → 落库（DB 元信息 + Qdrant 向量）。"""
    content = normalize_text(req.content)
    if not content:
        raise PlatformError(
            "KNOWLEDGE_CONTENT_EMPTY",
            "知识文档内容为空",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    settings = get_settings()
    source = req.source or req.title or "(untitled)"
    doc = KnowledgeDocument(
        title=req.title or "(untitled)",
        source=req.source,
        doc_type=req.doc_type,
        chunk_count=0,
        content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
    )
    db.add(doc)
    db.flush()  # 先拿 doc_id，保证每个 chunk 携带正确 doc_id（来源可追溯）

    chunks = build_chunks(
        doc.doc_id,
        content,
        source=source,
        chunk_size=settings.chunk_size,
        chunk_overlap=settings.chunk_overlap,
    )
    try:
        vecs = embedder.embed([c.text for c in chunks])
        embedded = [
            EmbeddedChunk(
                doc_id=c.doc_id,
                chunk_index=c.chunk_index,
                text=c.text,
                vector=v,
                source=c.source,
            )
            for c, v in zip(chunks, vecs)
        ]
        store.upsert(embedded)
    except Exception as e:  # noqa: BLE001
        db.rollback()
        raise PlatformError(
            "KNOWLEDGE_VECTOR_STORE_ERROR",
            f"向量化/写入向量库失败: {e}",
            category=ErrorCategory.DEPENDENCY_ERROR,
            http_status=502,
        ) from e

    doc.chunk_count = len(embedded)
    db.commit()
    db.refresh(doc)
    return doc


@router.get("/documents", response_model=KnowledgeDocumentListOut)
def list_documents(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(KnowledgeDocument)) or 0
    rows = db.scalars(
        select(KnowledgeDocument)
        .order_by(KnowledgeDocument.created_at.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return KnowledgeDocumentListOut(total=total, items=list(rows))


@router.get("/search", response_model=KnowledgeSearchOut)
def search(
    q: str | None = Query(None),
    top_k: int = Query(5, ge=1, le=50),
    store: VectorStore = Depends(get_knowledge_store),
    embedder: Embedder = Depends(get_knowledge_embedder),
):
    """语义检索：返回 top-k 相关片段（AC-2 结构）。"""
    if not q or not q.strip():
        raise PlatformError(
            "KNOWLEDGE_QUERY_EMPTY",
            "检索查询 q 不能为空",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    qvec = embedder.embed([q.strip()])[0]
    raw = store.search(qvec, top_k=top_k)
    hits = [
        KnowledgeSearchHit(
            text=h.text,
            score=h.score,
            doc_id=h.doc_id,
            source=h.source,
            chunk_index=h.chunk_index,
        )
        for h in raw
    ]
    return KnowledgeSearchOut(query=q, total=len(hits), hits=hits)


@router.delete("/documents/{doc_id}")
def delete_document(
    doc_id: str,
    db: Session = Depends(get_db),
    store: VectorStore = Depends(get_knowledge_store),
):
    """删除知识文档：同步清除 DB 记录与向量库中该文档全部 chunk（AC-3 索引一致性）。"""
    _doc_or_404(db, doc_id)
    store.delete_by_doc(doc_id)
    db.delete(db.get(KnowledgeDocument, doc_id))
    db.commit()
    return {"doc_id": doc_id, "deleted": True}
