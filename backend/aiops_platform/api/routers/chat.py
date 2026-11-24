"""Stage 7 智能对话 API：会话 CRUD + 流式问答（SSE）。

向量存储 / 嵌入器 / LLM 均经 FastAPI 依赖注入，测试可 override 为内存实现与 Mock。
"""
from __future__ import annotations

import json
from collections.abc import Iterator

from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory
from ...core.errors import PlatformError
from ...db.models_conversation import ChatFeedback, Conversation, ConversationMessage
from ...db.session import get_db
from ...modules.conversation.rag import get_or_raise_conversation, stream_answer
from ...modules.diagnosis.llm import LLMClient, get_llm
from ...modules.knowledge import Embedder, VectorStore
from ..deps import get_knowledge_embedder, get_knowledge_store
from ..schemas import (
    ChatFeedbackIn,
    ChatMessageCreate,
    ConversationListOut,
    ConversationMessageListOut,
    ConversationMessageOut,
    ConversationOut,
)

router = APIRouter(prefix="/api/chat", tags=["chat"])


@router.post("/conversations", response_model=ConversationOut, status_code=201)
def create_conversation(db: Session = Depends(get_db)):
    conv = Conversation()
    db.add(conv)
    db.commit()
    db.refresh(conv)
    return conv


@router.get("/conversations", response_model=ConversationListOut)
def list_conversations(db: Session = Depends(get_db)):
    total = db.scalar(select(func.count()).select_from(Conversation)) or 0
    rows = db.scalars(select(Conversation).order_by(Conversation.updated_at.desc())).all()
    return ConversationListOut(total=total, items=list(rows))


@router.get("/conversations/{conversation_id}/messages", response_model=ConversationMessageListOut)
def list_messages(conversation_id: str, db: Session = Depends(get_db)):
    get_or_raise_conversation(db, conversation_id)
    rows = db.scalars(
        select(ConversationMessage)
        .where(ConversationMessage.conversation_id == conversation_id)
        .order_by(ConversationMessage.id.asc())
    ).all()
    ratings = {
        f.message_id: f.rating
        for f in db.scalars(
            select(ChatFeedback).where(ChatFeedback.message_id.in_([m.id for m in rows]))
        )
    }
    items = [
        ConversationMessageOut.model_validate(m).model_copy(update={"feedback": ratings.get(m.id)})
        for m in rows
    ]
    return ConversationMessageListOut(total=len(items), items=items)


@router.post("/messages/{message_id}/feedback")
def submit_feedback(message_id: int, req: ChatFeedbackIn, db: Session = Depends(get_db)):
    """助手消息点赞/点踩（幂等 upsert）；只允许对助手消息反馈。"""
    msg = db.get(ConversationMessage, message_id)
    if msg is None:
        raise PlatformError(
            "CHAT_MESSAGE_NOT_FOUND",
            f"消息不存在: {message_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    if msg.role != "assistant":
        raise PlatformError(
            "CHAT_FEEDBACK_NOT_ASSISTANT",
            "只能对助手回答进行反馈",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    row = db.scalar(select(ChatFeedback).where(ChatFeedback.message_id == message_id))
    if row is None:
        db.add(ChatFeedback(message_id=message_id, rating=req.rating))
    else:
        row.rating = req.rating
    db.commit()
    return {"message_id": message_id, "rating": req.rating}


@router.delete("/conversations/{conversation_id}")
def delete_conversation(conversation_id: str, db: Session = Depends(get_db)):
    conv = get_or_raise_conversation(db, conversation_id)
    db.delete(conv)
    db.commit()
    return {"conversation_id": conversation_id, "deleted": True}


def _sse_format(event: dict) -> str:
    if event.get("type") == "delta":
        return f"event: delta\ndata: {json.dumps({'text': event['text']}, ensure_ascii=False)}\n\n"
    return f"event: done\ndata: {json.dumps({'references': event.get('references', [])}, ensure_ascii=False)}\n\n"


@router.post("/conversations/{conversation_id}/messages")
def send_message(
    conversation_id: str,
    req: ChatMessageCreate,
    db: Session = Depends(get_db),
    store: VectorStore = Depends(get_knowledge_store),
    embedder: Embedder = Depends(get_knowledge_embedder),
    llm: LLMClient = Depends(get_llm),
):
    content = (req.content or "").strip()
    if not content:
        raise PlatformError(
            "CHAT_MESSAGE_EMPTY",
            "消息内容不能为空",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    # 流式开始前校验会话存在，避免 200 后才在流中断流
    get_or_raise_conversation(db, conversation_id)

    def event_stream() -> Iterator[str]:
        for event in stream_answer(db, conversation_id, content, store, embedder, llm):
            yield _sse_format(event)

    return StreamingResponse(event_stream(), media_type="text/event-stream")
