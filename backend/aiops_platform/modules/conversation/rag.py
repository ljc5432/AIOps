"""RAG 编排：检索 → 构造 prompt → 流式生成 → 持久化。

纯生成器，便于测试注入 MockLLM / 内存 VectorStore / FakeEmbedder。
不伪造证据（AC-4）：无检索命中时直接产出兜底文案，不调用 LLM。
"""
from __future__ import annotations

import logging
from collections.abc import Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.enums import ErrorCategory
from ...core.errors import PlatformError
from ...core.metrics import record_knowledge_retrieval
from ...core.time import utcnow
from ...db.models_conversation import Conversation, ConversationMessage
from ...modules.diagnosis.llm import LLMClient, MockLLM
from ...modules.knowledge import Embedder, VectorStore
from ...modules.knowledge.types import SearchHit

SYSTEM_PROMPT = (
    "你是一个 AIOps 知识库问答助手，服务于线上故障排查。必须严格遵守：\n"
    "1. 只能使用【知识库片段】中的信息回答，禁止引入片段之外的实体、指标、命令、数值或结论；"
    "常识性的通用排查思路也必须标注为「片段未覆盖」。\n"
    "2. 每条关键结论后用方括号标注依据编号，例如 [1]、[1][3]；编号必须真实存在于片段列表。\n"
    "3. 片段不足以回答时，直接说明「知识库未覆盖」并指出缺失的信息，不要猜测或补全。\n"
    "4. 片段之间若相互矛盾，明确指出冲突并说明无法据此定论。\n"
    "5. 用简体中文作答：先给结论，再给可执行的排查步骤；优先用有序列表，避免空泛套话。\n"
    "6. 用 Markdown 组织答案：小标题用 ###，步骤用有序列表，命令/字段名用行内代码；"
    "不要输出 HTML 标签，也不要用表格。"
)

NO_HIT_FALLBACK = (
    "知识库中未找到与该问题相关的内容，无法给出可靠回答。"
    "请尝试换一种问法，或先导入相关知识文档。"
)

HISTORY_ROUNDS = 6  # 最近 N 轮（一轮 = 一条 user + 一条 assistant）

logger = logging.getLogger(__name__)

# 多轮追问改写：把「它/这个/那……」这类依赖上下文的短问改写为可独立检索的问句，
# 只用改写结果去检索，回答仍针对用户原话（避免答非所问）。
REWRITE_SYSTEM = (
    "你是检索查询改写器。结合对话历史，把用户的最新问题改写为一条不依赖上下文、"
    "可独立用于知识库检索的完整问句。只输出改写后的问句本身，不要解释、不要加引号；"
    "若最新问题本身已足够完整，原样返回。"
)
_CONTEXT_HINTS = (
    "它", "他", "她", "这个", "那个", "该", "此", "上述", "上面", "刚才",
    "之前", "这种", "这类", "还有", "继续", "为什么", "怎么办", "怎么处理",
)
REWRITE_MAX_LEN = 12  # 短问句默认视为依赖上下文
REWRITE_MAX_OUTPUT = 60  # 改写结果超过该长度视为模型跑题（正常问句不会这么长）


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


def filter_hits(hits: list[SearchHit], settings) -> list[SearchHit]:
    """检索结果过滤策略：先绝对下限，再按 top1 相对阈值裁尾。供问答与离线评测共用。"""
    if settings.knowledge_min_score > 0:
        hits = [h for h in hits if h.score >= settings.knowledge_min_score]
    if hits and settings.knowledge_relative_score > 0:
        cutoff = max(h.score for h in hits) * settings.knowledge_relative_score
        hits = [h for h in hits if h.score >= cutoff]
    return hits


# 相关性判定：向量阈值无法区分「同领域但知识库没有答案」的问题（如 JVM 调参、K8s 排障），
# 交给 LLM 判断片段是否属于同一具体排查场景；只输出 YES/NO，避免把判定理由混进答案。
# 注意：判定过严会误伤「只提到部分线索」的可回答问题（实测严格版本误拒 13/97），
# 因此规则放宽为「相关背景或排查方向」也算相关，仅当片段属于同一大类但针对另一项具体任务时判否。
RELEVANCE_SYSTEM = (
    "你是知识库检索相关性判定器。判断【片段】是否与【问题】属于同一具体排查场景，"
    "能提供直接依据或相关背景。\n"
    "规则：\n"
    "1. 片段涉及问题所指的技术对象、命令、指标、现象，或给出相关背景与排查方向 → YES。\n"
    "2. 片段虽然同属数据库/缓存/容器等大类，但针对的是另一项具体任务"
    "（如问主从复制却只讲连接池、问备份却只讲连接耗尽）→ NO。\n"
    "3. 片段完全在其他技术领域 → NO。\n"
    "只输出 YES 或 NO。"
)
RELEVANCE_MAX_SNIPPETS = 5
RELEVANCE_SNIPPET_CHARS = 500


def build_relevance_prompt(question: str, hits: list[SearchHit]) -> str:
    parts = [f"【用户问题】{question}", "", "【知识库片段】"]
    for i, h in enumerate(hits[:RELEVANCE_MAX_SNIPPETS], 1):
        parts.append(f"[{i}] 来源：{h.source or '(unknown)'}")
        parts.append(h.text.strip()[:RELEVANCE_SNIPPET_CHARS])
        parts.append("")
    parts.append("这些片段能否支撑回答该问题？只回答 YES 或 NO。")
    return "\n".join(parts)


def is_relevant(question: str, hits: list[SearchHit], llm: LLMClient) -> bool:
    """判定检索片段是否与问题相关。未启用/离线 Mock/调用失败时一律按可回答处理（fail-open）。"""
    settings = get_settings()
    if not settings.knowledge_relevance_gate or not hits or isinstance(llm, MockLLM):
        return True
    try:
        raw = llm.complete(build_relevance_prompt(question, hits), system=RELEVANCE_SYSTEM)
    except Exception as exc:  # 判定是增强项，失败不应阻断正常问答
        logger.warning("相关性判定失败，按可回答处理: %s", exc)
        return True
    text = (raw or "").strip()
    if not text:
        return True
    head = text.splitlines()[0].strip().upper()[:8]
    if head.startswith(("NO", "否", "不相关", "无法")):
        return False
    return True


def needs_query_rewrite(message: str, history: list[ConversationMessage]) -> bool:
    """判断当前问题是否依赖上文：无历史无需改写；短句或含指代词视为追问。"""
    if not history:
        return False
    text = message.strip()
    return len(text) <= REWRITE_MAX_LEN or any(hint in text for hint in _CONTEXT_HINTS)


def build_rewrite_prompt(message: str, history: list[ConversationMessage]) -> str:
    parts = ["【对话历史】"]
    for m in history[-4:]:  # 改写只需要最近 2 轮，控制 token
        role = "用户" if m.role == "user" else "助手"
        parts.append(f"{role}: {m.content.strip().replace(chr(10), ' ')[:200]}")
    parts.append("")
    parts.append(f"【最新问题】{message.strip()}")
    parts.append("请输出改写后的检索问句：")
    return "\n".join(parts)


def rewrite_query(message: str, history: list[ConversationMessage], llm: LLMClient) -> str:
    """多轮追问改写为独立检索问句；未启用/失败/结果异常时回退原句，绝不阻断问答。"""
    settings = get_settings()
    if (
        not settings.chat_query_rewrite
        or not settings.llm_api_key  # 无 key 时为 MockLLM，改写无意义
        or not needs_query_rewrite(message, history)
    ):
        return message
    try:
        raw = llm.complete(build_rewrite_prompt(message, history), system=REWRITE_SYSTEM)
    except Exception as exc:  # 改写是增强项，失败不能影响主流程
        logger.warning("追问改写失败，回退原句: %s", exc)
        return message
    rewritten = (raw or "").strip().strip("\"'“”‘’`").splitlines()[0].strip() if (raw or "").strip() else ""
    if not (2 <= len(rewritten) <= REWRITE_MAX_OUTPUT):
        return message
    if rewritten != message:
        logger.info("多轮追问改写: %s -> %s", message, rewritten)
    return rewritten


def build_prompt(user_message: str, hits: list[SearchHit], history: list[ConversationMessage]) -> tuple[str, str]:
    parts: list[str] = []
    parts.append("以下是从故障知识库按相关度降序检索到的片段。\n")
    if hits:
        parts.append("【知识库片段】")
        for i, h in enumerate(hits, 1):
            src = h.source or "(unknown)"
            parts.append(f"[{i}] 来源：{src}（相关度 {h.score:.2f}）")
            parts.append(h.text.strip())
            parts.append("")
    else:
        parts.append("【知识库片段】（无命中片段）")
        parts.append("")
    if history:
        # 历史仅用于理解指代/上下文，明确声明不作为事实依据，避免模型把上一轮回答当证据复用
        parts.append("【对话历史】（仅用于理解指代，不得作为事实依据）")
        for m in history:
            role = "用户" if m.role == "user" else "助手"
            parts.append(f"{role}: {m.content}")
        parts.append("")
    parts.append("【当前问题】")
    parts.append(user_message)
    parts.append("")
    parts.append(
        "请基于上述片段作答：先给结论，再给可执行步骤；"
        "每条关键结论标注来源编号 [n]；片段未覆盖的内容明确写「知识库未覆盖」，不要推测。"
    )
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

    # 2. 历史上下文（最近 6 轮，不含当前用户消息）；追问先改写为独立问句再检索
    history = fetch_history(db, conversation_id, before_message_id=user_msg.id)
    retrieval_query = rewrite_query(user_message, history, llm)

    # 3. 检索 top-k，先按绝对下限过滤，再按相对阈值裁掉明显弱于 top1 的尾部
    settings = get_settings()
    qvec = embedder.embed([retrieval_query])[0]
    hits = filter_hits(store.search(qvec, top_k=settings.knowledge_top_k), settings)
    if hits and not is_relevant(retrieval_query, hits, llm):
        logger.info("相关性判定未通过，返回兜底（问题: %s）", user_message[:80])
        hits = []
    record_knowledge_retrieval(len(hits))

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
