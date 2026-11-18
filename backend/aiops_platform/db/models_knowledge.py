"""Stage 4 知识库数据模型：知识文档元信息。

设计遵循 Part-0.3 约定：
- ID 前缀 kdoc_（知识文档）。
- 跨表引用用普通字符串列（不强制外键），与 Stage 1-4 一致。
- 文档向量片段存于 Qdrant，本表仅存文档元信息与 chunk 计数，保持来源可追溯。
- 本表只读写入自身产物，不修改 M1-M4 既有表。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class KnowledgeDocument(Base):
    """一条导入的知识文档元信息（kdoc_）；向量片段由 Qdrant 承载。"""

    __tablename__ = "knowledge_documents"

    doc_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("kdoc"))
    title: Mapped[str] = mapped_column(String(256), nullable=False)
    source: Mapped[str | None] = mapped_column(String(512), nullable=True)  # 文件名 / URL / 人工录入标记
    doc_type: Mapped[str] = mapped_column(String(32), nullable=False, default="markdown")  # markdown / text
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
