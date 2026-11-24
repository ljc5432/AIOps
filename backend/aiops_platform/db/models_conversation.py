"""Stage 7 智能对话：会话与消息持久化模型。

设计遵循现有约定：
- ID 前缀 conv_（会话）；消息用自增主键。
- 跨表引用用外键 + 级联删除（会话删除则消息清除）。
- 助手消息的 references 存 JSON（本次检索命中片段），保持来源可追溯。
- 新增表 conversations / conversation_messages，不修改 M1-M6 既有表。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class Conversation(Base):
    __tablename__ = "conversations"

    conversation_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("conv"))
    title: Mapped[str] = mapped_column(String(256), nullable=False, default="新对话")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    messages: Mapped[list["ConversationMessage"]] = relationship(
        back_populates="conversation", cascade="all, delete-orphan", order_by="ConversationMessage.id"
    )


class ConversationMessage(Base):
    __tablename__ = "conversation_messages"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    conversation_id: Mapped[str] = mapped_column(
        String(64), ForeignKey("conversations.conversation_id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # user / assistant
    content: Mapped[str] = mapped_column(Text, nullable=False)
    references: Mapped[list | None] = mapped_column(JSON, nullable=True)  # 助手消息的检索引用片段
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)

    conversation: Mapped["Conversation"] = relationship(back_populates="messages")


class ChatFeedback(Base):
    """助手消息的点赞/点踩反馈（一条消息最多一条记录，重复提交即更新）。"""

    __tablename__ = "chat_feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    message_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("conversation_messages.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )
    rating: Mapped[str] = mapped_column(String(8), nullable=False)  # up / down
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
