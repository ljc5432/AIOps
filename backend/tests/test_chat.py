"""Stage 7 智能对话：会话 CRUD + RAG 流式问答（SSE）离线测试。

注入 MockLLM / InMemoryVectorStore / FakeEmbedder / 内存 sqlite，覆盖：
- 会话创建 / 列表 / 历史 / 删除（AC-1/6/7）
- SSE 流式分块 + done 事件携带 references（AC-2/3）
- 无命中兜底不伪造（AC-4）
- 多轮上下文注入 LLM prompt（AC-5）
- Mock 降级端到端（AC-8）
"""
import json
import time

import pytest
from fastapi.testclient import TestClient

from aiops_platform.api.deps import get_knowledge_embedder, get_knowledge_store
from aiops_platform.config import get_settings
from aiops_platform.db.models_conversation import ConversationMessage
from aiops_platform.db.session import get_session_factory
from aiops_platform.main import app
from aiops_platform.modules.diagnosis.llm import MockLLM, get_llm
from aiops_platform.modules.knowledge import FakeEmbedder, InMemoryVectorStore
from aiops_platform.modules.knowledge.types import EmbeddedChunk, SearchHit


def _parse_sse(raw: str) -> list[dict]:
    events: list[dict] = []
    cur: dict = {}
    for line in raw.splitlines():
        if line.startswith("event: "):
            cur["event"] = line[7:].strip()
        elif line.startswith("data: "):
            cur["data"] = line[6:]
        elif line == "":
            if cur:
                events.append(cur)
                cur = {}
    if cur:
        events.append(cur)
    return events


def _deltas(events: list[dict]) -> list[str]:
    return [json.loads(e["data"])["text"] for e in events if e.get("event") == "delta"]


def _done_refs(events: list[dict]) -> list[dict]:
    for e in events:
        if e.get("event") == "done":
            return json.loads(e["data"]).get("references", [])
    return []


def _seed(store: InMemoryVectorStore, emb: FakeEmbedder, items: list[tuple[str, str, str]]) -> None:
    vecs = emb.embed([t for _, t, _ in items])
    chunks = [
        EmbeddedChunk(doc_id=d, chunk_index=i, text=t, vector=v, source=s)
        for i, ((d, t, s), v) in enumerate(zip(items, vecs))
    ]
    store.upsert(chunks)


@pytest.fixture
def chat_env():
    store = InMemoryVectorStore()
    emb = FakeEmbedder()
    llm = MockLLM()
    app.dependency_overrides[get_knowledge_store] = lambda: store
    app.dependency_overrides[get_knowledge_embedder] = lambda: emb
    app.dependency_overrides[get_llm] = lambda: llm
    # 结构测试用 FakeEmbedder（哈希随机向量，余弦≈0 无语义），需关闭相关度阈值，
    # 否则所有片段都会被 min_score 过滤。阈值本身的行为由下方专门用例覆盖。
    settings = get_settings()
    original_min_score = settings.knowledge_min_score
    original_relative = settings.knowledge_relative_score
    original_key = settings.llm_api_key
    settings.knowledge_min_score = 0.0
    settings.knowledge_relative_score = 0.0
    # 容器环境可能已注入真实 key；测试必须与宿主机环境解耦，默认关闭追问改写
    settings.llm_api_key = ""
    try:
        with TestClient(app) as c:
            yield c, store, emb, llm
    finally:
        settings.knowledge_min_score = original_min_score
        settings.knowledge_relative_score = original_relative
        settings.llm_api_key = original_key
        app.dependency_overrides.clear()


# ---------- TR-3.1：创建会话 ----------
def test_create_conversation(chat_env):
    client, *_ = chat_env
    r = client.post("/api/chat/conversations")
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["conversation_id"].startswith("conv_")
    assert body["title"] == "新对话"
    assert body["created_at"]
    assert body["updated_at"]


# ---------- TR-3.2 + TR-3.3：流式分块 + 引用关联 ----------
def test_stream_with_hits_returns_deltas_and_references(chat_env):
    client, store, emb, llm = chat_env
    _seed(store, emb, [("kdoc_1", "数据库连接池耗尽时应检查 processlist 与连接池配置。", "runbook.md")])

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})
    assert r.status_code == 200, r.text
    assert "text/event-stream" in r.headers["content-type"]

    events = _parse_sse(r.text)
    deltas = _deltas(events)
    assert len(deltas) >= 2, f"应分块输出，实际 {len(deltas)} 块"
    assert "".join(deltas) == llm._response

    refs = _done_refs(events)
    assert refs, "有命中时 done 事件应携带 references"
    assert refs[0]["text"]
    assert refs[0]["source"] == "runbook.md"
    assert refs[0]["doc_id"] == "kdoc_1"

    # 历史消息里 assistant 消息也带 references（持久化）
    msgs = client.get(f"/api/chat/conversations/{conv['conversation_id']}/messages").json()
    assistant = [m for m in msgs["items"] if m["role"] == "assistant"]
    assert assistant and assistant[0]["references"]
    assert assistant[0]["references"][0]["source"] == "runbook.md"


# ---------- TR-3.4：无命中兜底不伪造 ----------
def test_no_hit_fallback_no_fabrication(chat_env):
    client, store, emb, llm = chat_env  # store 为空

    conv = client.post("/api/chat/conversations").json()
    fake_entity = "不存在的指标 XYZ_999"
    r = client.post(
        f"/api/chat/conversations/{conv['conversation_id']}/messages",
        json={"content": f"{fake_entity} 的值是多少"},
    )
    assert r.status_code == 200, r.text
    events = _parse_sse(r.text)
    answer = "".join(_deltas(events))
    assert "未找到" in answer
    assert fake_entity not in answer  # 不回显/编造
    assert _done_refs(events) == []
    # 无命中时不应调用 LLM（保证不伪造）
    assert llm.calls == []

    msgs = client.get(f"/api/chat/conversations/{conv['conversation_id']}/messages").json()
    assistant = [m for m in msgs["items"] if m["role"] == "assistant"]
    assert assistant[0]["references"] is None


# ---------- Prompt 契约：来源编号 + 相关度 + 引用约束 ----------
def test_prompt_contains_citation_contract(chat_env):
    """片段带编号/来源/相关度，system 明确要求引用与「知识库未覆盖」兜底。"""
    client, store, emb, llm = chat_env
    _seed(store, emb, [("kdoc_1", "连接池耗尽时检查 processlist。", "runbook.md")])

    conv = client.post("/api/chat/conversations").json()
    client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})

    call = llm.calls[0]
    prompt, system = call["prompt"], call["system"]
    assert "[1] 来源：runbook.md（相关度" in prompt
    assert "[n]" in prompt
    assert "知识库未覆盖" in prompt
    assert "只能使用【知识库片段】中的信息回答" in system
    assert "不要猜测或补全" in system


# ---------- 相关度阈值：低分片段不得进入 prompt ----------
class _ScoredStore:
    """按固定分数返回结果的桩，用于断言 min_score 过滤行为。"""

    def __init__(self, hits: list[SearchHit]):
        self._hits = hits

    def upsert(self, chunks):
        return 0

    def search(self, query_vector, top_k=5):
        return self._hits[:top_k]

    def delete_by_doc(self, doc_id):
        return 0

    def count(self):
        return len(self._hits)


def _scored_hits(pairs: list[tuple[str, float]]) -> list[SearchHit]:
    return [
        SearchHit(text=t, score=s, doc_id=f"kdoc_{i}", source=f"doc_{i}.md", chunk_index=i)
        for i, (t, s) in enumerate(pairs)
    ]


def test_min_score_filters_irrelevant_chunks(chat_env, monkeypatch):
    """低于阈值的片段被丢弃：references 与 prompt 只保留高分片段。"""
    client, _, _, llm = chat_env
    monkeypatch.setattr(get_settings(), "knowledge_min_score", 0.4)
    hits = _scored_hits([("无关片段：今日午饭推荐", 0.26), ("数据库连接池排查步骤", 0.72)])
    app.dependency_overrides[get_knowledge_store] = lambda: _ScoredStore(hits)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})
    assert r.status_code == 200, r.text

    refs = _done_refs(_parse_sse(r.text))
    assert [x["score"] for x in refs] == [0.72]
    assert len(llm.calls) == 1
    assert "无关片段" not in llm.calls[0]["prompt"]
    assert "数据库连接池排查步骤" in llm.calls[0]["prompt"]


def test_relative_score_trims_weak_tail(chat_env, monkeypatch):
    """绝对分过线但明显弱于 top1 的片段（< top1*ratio）被裁掉。"""
    client, _, _, llm = chat_env
    settings = get_settings()
    monkeypatch.setattr(settings, "knowledge_min_score", 0.4)
    monkeypatch.setattr(settings, "knowledge_relative_score", 0.85)
    hits = _scored_hits(
        [("连接池排查步骤 A", 0.72), ("连接池排查步骤 B", 0.67), ("弱相关片段 C", 0.55)]
    )
    app.dependency_overrides[get_knowledge_store] = lambda: _ScoredStore(hits)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})
    assert r.status_code == 200, r.text

    refs = _done_refs(_parse_sse(r.text))
    assert [x["score"] for x in refs] == [0.72, 0.67]
    assert "弱相关片段 C" not in llm.calls[0]["prompt"]
    assert "连接池排查步骤 B" in llm.calls[0]["prompt"]


def test_all_hits_below_min_score_falls_back(chat_env, monkeypatch):
    """全部片段低于阈值时等同于无命中：不调 LLM、无 references、给出兜底文案。"""
    client, _, _, llm = chat_env
    monkeypatch.setattr(get_settings(), "knowledge_min_score", 0.4)
    hits = _scored_hits([("无关片段 A", 0.26), ("无关片段 B", 0.21)])
    app.dependency_overrides[get_knowledge_store] = lambda: _ScoredStore(hits)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "今天午饭吃什么"})
    assert r.status_code == 200, r.text

    events = _parse_sse(r.text)
    assert "未找到" in "".join(_deltas(events))
    assert _done_refs(events) == []
    assert llm.calls == []


# ---------- 多轮追问：检索用改写句，回答仍针对原话 ----------
class _RecordingEmbedder(FakeEmbedder):
    def __init__(self):
        super().__init__()
        self.texts: list[str] = []

    def embed(self, texts):
        self.texts.extend(texts)
        return super().embed(texts)


class _RewritingLLM(MockLLM):
    def __init__(self, rewrite: str = "数据库连接池耗尽 排查 步骤", fail: bool = False):
        super().__init__()
        self._rewrite = rewrite
        self._fail = fail
        self.rewrites = 0

    def complete(self, prompt, system=None):
        self.rewrites += 1
        if self._fail:
            raise RuntimeError("rewrite boom")
        return self._rewrite


def test_followup_uses_rewritten_query_for_retrieval(chat_env, monkeypatch):
    client, store, _, _ = chat_env
    embedder = _RecordingEmbedder()
    llm = _RewritingLLM()
    app.dependency_overrides[get_knowledge_embedder] = lambda: embedder
    app.dependency_overrides[get_llm] = lambda: llm
    monkeypatch.setattr(get_settings(), "llm_api_key", "test-key")
    _seed(store, FakeEmbedder(), [("kdoc_1", "连接池排查步骤：检查 processlist。", "db.md")])

    conv = client.post("/api/chat/conversations").json()
    cid = conv["conversation_id"]
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "数据库连接池耗尽怎么办"})
    assert llm.rewrites == 0, "首轮无历史不应改写"

    embedder.texts.clear()
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "它的具体排查步骤呢"})
    assert llm.rewrites == 1, "指代型追问应触发改写"
    assert embedder.texts == ["数据库连接池耗尽 排查 步骤"], "检索应使用改写后的问句"
    assert "它的具体排查步骤呢" in llm.calls[-1]["prompt"], "回答仍应针对用户原话"


def test_rewrite_failure_falls_back_to_original_query(chat_env, monkeypatch):
    client, store, _, _ = chat_env
    embedder = _RecordingEmbedder()
    llm = _RewritingLLM(fail=True)
    app.dependency_overrides[get_knowledge_embedder] = lambda: embedder
    app.dependency_overrides[get_llm] = lambda: llm
    monkeypatch.setattr(get_settings(), "llm_api_key", "test-key")
    _seed(store, FakeEmbedder(), [("kdoc_1", "连接池排查步骤：检查 processlist。", "db.md")])

    conv = client.post("/api/chat/conversations").json()
    cid = conv["conversation_id"]
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "数据库连接池耗尽怎么办"})

    embedder.texts.clear()
    r = client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "它的具体排查步骤呢"})
    assert r.status_code == 200, r.text
    assert llm.rewrites == 1
    assert embedder.texts == ["它的具体排查步骤呢"], "改写失败应回退原句检索"


# ---------- TR-3.5：多轮上下文 ----------
def test_multi_turn_context_in_prompt(chat_env):
    client, store, emb, llm = chat_env
    _seed(store, emb, [("kdoc_1", "CPU 飙升高峰通常由慢 SQL 或死循环引起。", "runbook.md")])

    conv = client.post("/api/chat/conversations").json()
    cid = conv["conversation_id"]
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "CPU 很高怎么排查"})
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "它的常见原因是什么"})

    assert len(llm.calls) == 2
    second_prompt = llm.calls[1]["prompt"]
    # 第二轮 prompt 应含上一轮的用户问题与助手回答
    assert "CPU 很高怎么排查" in second_prompt
    assert llm._response in second_prompt
    assert "对话历史" in second_prompt


# ---------- TR-3.6：级联删除 ----------
def test_delete_conversation_cascades_messages(chat_env):
    client, store, emb, _ = chat_env
    _seed(store, emb, [("kdoc_1", "一些知识内容。", "a.md")])
    conv = client.post("/api/chat/conversations").json()
    cid = conv["conversation_id"]
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "你好"})

    # 删除前消息存在
    db = get_session_factory()()
    try:
        before = db.query(ConversationMessage).filter(ConversationMessage.conversation_id == cid).count()
        assert before >= 2
    finally:
        db.close()

    r = client.delete(f"/api/chat/conversations/{cid}")
    assert r.status_code == 200, r.text

    listed = client.get("/api/chat/conversations").json()
    assert all(c["conversation_id"] != cid for c in listed["items"])

    # 级联：消息被清除
    db = get_session_factory()()
    try:
        after = db.query(ConversationMessage).filter(ConversationMessage.conversation_id == cid).count()
        assert after == 0
    finally:
        db.close()

    # 访问已删除会话 → 404
    assert client.get(f"/api/chat/conversations/{cid}/messages").status_code == 404
    assert client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "x"}).status_code == 404


# ---------- 持久化 / 列表 / 错误参数 ----------
def test_conversation_persistence_and_list(chat_env):
    client, *_ = chat_env
    c1 = client.post("/api/chat/conversations").json()
    c2 = client.post("/api/chat/conversations").json()
    listed = client.get("/api/chat/conversations").json()
    ids = {c["conversation_id"] for c in listed["items"]}
    assert c1["conversation_id"] in ids and c2["conversation_id"] in ids
    assert listed["total"] >= 2


def test_empty_message_rejected(chat_env):
    client, *_ = chat_env
    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "   "})
    assert r.status_code == 400


# ---------- 活跃会话置顶（发送消息刷新 updated_at） ----------
def test_active_conversation_bumped_to_top(chat_env):
    client, store, emb, _ = chat_env
    _seed(store, emb, [("kdoc_1", "一些知识内容。", "a.md")])
    older = client.post("/api/chat/conversations").json()
    time.sleep(0.1)
    newer = client.post("/api/chat/conversations").json()

    # 创建更晚的 newer 默认在前
    listed = client.get("/api/chat/conversations").json()
    assert listed["items"][0]["conversation_id"] == newer["conversation_id"]

    # 向更旧的 older 发消息后，older 应置顶（updated_at 被刷新）
    client.post(f"/api/chat/conversations/{older['conversation_id']}/messages", json={"content": "你好"})
    listed = client.get("/api/chat/conversations").json()
    assert listed["items"][0]["conversation_id"] == older["conversation_id"]


# ---------- 回答反馈：upsert + 列表带出 ----------
def test_feedback_upsert_and_listing(chat_env):
    client, store, emb, _ = chat_env
    _seed(store, emb, [("kdoc_1", "连接池排查步骤：检查 processlist。", "db.md")])
    conv = client.post("/api/chat/conversations").json()
    cid = conv["conversation_id"]
    client.post(f"/api/chat/conversations/{cid}/messages", json={"content": "连接池满了怎么办"})

    items = client.get(f"/api/chat/conversations/{cid}/messages").json()["items"]
    user_msg = next(m for m in items if m["role"] == "user")
    assistant = next(m for m in items if m["role"] == "assistant")
    assert assistant["feedback"] is None

    r = client.post(f"/api/chat/messages/{assistant['id']}/feedback", json={"rating": "up"})
    assert r.status_code == 200 and r.json()["rating"] == "up"
    items = client.get(f"/api/chat/conversations/{cid}/messages").json()["items"]
    assert next(m for m in items if m["id"] == assistant["id"])["feedback"] == "up"

    # 再次提交为 down：同一条记录被更新而非新增
    assert client.post(f"/api/chat/messages/{assistant['id']}/feedback", json={"rating": "down"}).status_code == 200
    items = client.get(f"/api/chat/conversations/{cid}/messages").json()["items"]
    assert next(m for m in items if m["id"] == assistant["id"])["feedback"] == "down"

    # 非法目标：不存在的消息 404，用户消息 400，非法取值 422
    assert client.post("/api/chat/messages/99999999/feedback", json={"rating": "up"}).status_code == 404
    assert client.post(f"/api/chat/messages/{user_msg['id']}/feedback", json={"rating": "up"}).status_code == 400
    assert client.post(f"/api/chat/messages/{assistant['id']}/feedback", json={"rating": "meh"}).status_code == 422
