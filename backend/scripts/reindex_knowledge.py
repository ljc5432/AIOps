"""按 runbooks 源文件重建知识库向量（切块策略或嵌入模型变更后使用）。

做的事：按 KnowledgeDocument.source 找到对应 md → 重新切块 → 重新嵌入 →
删除该文档旧向量 → 写入新向量 → 更新 chunk_count / content_hash。
幂等：可重复执行；数据库元信息（doc_id）保持不变，引用关系不失效。

运行（容器内）::

    docker exec deploy-backend-1 python /app/scripts/reindex_knowledge.py
"""
from __future__ import annotations

import hashlib
import sys
from pathlib import Path

from sqlalchemy import select

_BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(_BACKEND))

from aiops_platform.config import get_settings  # noqa: E402
from aiops_platform.db.models_knowledge import KnowledgeDocument  # noqa: E402
from aiops_platform.db.session import get_session_factory, init_db  # noqa: E402
from aiops_platform.modules.knowledge import build_chunks, normalize_text  # noqa: E402
from aiops_platform.modules.knowledge.collection import get_qdrant_client  # noqa: E402
from aiops_platform.modules.knowledge.embeddings import get_embedder  # noqa: E402
from aiops_platform.modules.knowledge.store import QdrantVectorStore  # noqa: E402
from aiops_platform.modules.knowledge.types import EmbeddedChunk  # noqa: E402

RUNBOOKS_DIR = _BACKEND / "data" / "knowledge" / "runbooks"


def main() -> int:
    init_db()
    settings = get_settings()
    store = QdrantVectorStore(client=get_qdrant_client())
    embedder = get_embedder()
    db = get_session_factory()()
    try:
        total = 0
        for md in sorted(RUNBOOKS_DIR.glob("*.md")):
            doc = db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source == md.name))
            if doc is None:
                print(f"[reindex] 跳过 {md.name}：数据库中无记录（请先运行 seed_demo_data.py）")
                continue
            content = normalize_text(md.read_text(encoding="utf-8"))
            if not content:
                print(f"[reindex] 跳过 {md.name}：内容为空")
                continue
            chunks = build_chunks(
                doc.doc_id,
                content,
                source=md.name,
                chunk_size=settings.chunk_size,
                chunk_overlap=settings.chunk_overlap,
            )
            vecs = embedder.embed([c.text for c in chunks])
            store.delete_by_doc(doc.doc_id)
            store.upsert(
                [
                    EmbeddedChunk(
                        doc_id=c.doc_id,
                        chunk_index=c.chunk_index,
                        text=c.text,
                        vector=v,
                        source=c.source,
                    )
                    for c, v in zip(chunks, vecs)
                ]
            )
            doc.chunk_count = len(chunks)
            doc.content_hash = hashlib.sha256(content.encode("utf-8")).hexdigest()
            db.commit()
            total += len(chunks)
            print(f"[reindex] {md.name}: {len(chunks)} chunks")
        print(f"[reindex] DONE: chunks={total}, vectors={store.count()}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
