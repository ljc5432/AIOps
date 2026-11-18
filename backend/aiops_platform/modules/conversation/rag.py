"""RAG 编排：检索 → 构造 prompt → 流式生成 → 持久化。

纯生成器，便于测试注入 MockLLM / 内存 VectorStore / FakeEmbedder。
不伪造证据（AC-4）：无检索命中时直接产出兜底文案，不调用 LLM。
"""
from __future__ import annotations

from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory
from ...core.errors import PlatformError
from ...core.time import utcnow
from ...db.models_conversation import Conversation, ConversationMessage
from ...modules.diagnosis.llm import LLMClient
from ...modules.knowledge import Embedder, VectorStore
from ...modules.knowledge.types import SearchHit

SYSTEM_PROMPT = (
    "你是一个 AIOps 知识库问答助手。只能基于给定的知识库片段回答用户问题；"
    "如果片段中没有相关信息，必须明确告知「知识库中未找到相关内容」，"
    "不得编造实体、指标值、日志内容或未经证实的结论。"
)

NO_HIT_FALLBACK = (
    "知识库中未找到与该问题相关的内容，无法给出可靠回答。"
    "请尝试换一种问法，或先导入相关知识文档。"
)

TOP_K = 5
HISTORY_ROUNDS = 6  # 最近 N 轮（一轮 = 一条 user + 一条 assistant）


def get_or_raise_conversation(db: Session, conversation_id: str) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None:
        raise PlatformError(
            "CONVERSATION_NOT_FOUND",
            f"会话不存在: {conversation_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return conv


def serialize_references(hits: list[SearchHit]) -> list[dict]:
    return [
        {
            "text": h.text,
            "score": float(h.score),
            "doc_id": h.doc_id,
            "source": h.source,
            "chunk_index": h.chunk_index,
        }
        for h in hits
    ]


def fetch_history(db: Session, conversation_id: str, before_message_id: int | None) -> list[ConversationMessage]:
    """取该会话最近 HISTORY_ROUNDS 轮历史（排除当前消息），按 id 正序返回供拼 prompt。"""
    stmt = select(ConversationMessage).where(ConversationMessage.conversation_id == conversation_id)
    if before_message_id is not None:
        stmt = stmt.where(ConversationMessage.id < before_message_id)
    stmt = stmt.order_by(ConversationMessage.id.desc()).limit(HISTORY_ROUNDS * 2)
    rows = list(db.scalars(stmt).all())
    rows.reverse()
    return rows


def build_prompt(user_message: str, hits: list[SearchHit], history: list[ConversationMessage]) -> tuple[str, str]:
    parts: list[str] = []
    parts.append("请基于以下知识库片段回答用户最后的问题。只能使用片段中出现的信息，不得编造。\n")
    if hits:
        parts.append("【知识库片段】")
        for i, h in enumerate(hits, 1):
            src = h.source or "(unknown)"
            parts.append(f"{i}. [{src}] {h.text}")
    else:
        parts.append("【知识库片段】（无命中片段）")
    parts.append("")
    if history:
        parts.append("【对话历史】")
        for m in history:
            role = "用户" if m.role == "user" else "助手"
            parts.append(f"{role}: {m.content}")
        parts.append("")
    parts.append("【当前问题】")
    parts.append(user_message)
    return SYSTEM_PROMPT, "\n".join(parts)


def stream_answer(
    db: Session,
    conversation_id: str,
    user_message: str,
    store: VectorStore,
    embedder: Embedder,
    llm: LLMClient,
) -> Iterator[dict]:
    """流式生成回答：依次产出 {"type":"delta","text":...}，最后产出 {"type":"done","references":[...]}。

    副作用：持久化用户消息与助手消息（assistant 消息携带 references JSON）。
    """
    conv = get_or_raise_conversation(db, conversation_id)

    # 1. 持久化用户消息
    user_msg = ConversationMessage(conversation_id=conversation_id, role="user", content=user_message)
    db.add(user_msg)
    db.commit()
    db.refresh(user_msg)

    # 2. 检索 top-k
    qvec = embedder.embed([user_message])[0]
    hits = store.search(qvec, top_k=TOP_K)

    # 3. 历史上下文（最近 6 轮，不含当前用户消息）
    history = fetch_history(db, conversation_id, before_message_id=user_msg.id)

    references = serialize_references(hits)

    if not hits:
        # 无命中：不调 LLM，直接兜底，保证不伪造（AC-4）
        full = NO_HIT_FALLBACK
        yield {"type": "delta", "text": full}
    else:
        system, prompt = build_prompt(user_message, hits, history)
        full = ""
        for chunk in llm.stream(prompt, system=system):
            if not chunk:
                continue
            full += chunk
            yield {"type": "delta", "text": chunk}

    # 4. 持久化助手消息；显式刷新 conv.updated_at（仅新增子行不会触发父行 onupdate），
    #    使会话列表按最近活跃置顶。
    assistant_msg = ConversationMessage(
        conversation_id=conversation_id,
        role="assistant",
        content=full,
        references=references or None,
    )
    db.add(assistant_msg)
    conv.updated_at = utcnow()
    db.commit()

    yield {"type": "done", "references": references}
