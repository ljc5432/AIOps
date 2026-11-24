"""P2 知识库相关性判定：LLM 判定片段能否支撑回答，判定失败 fail-open。"""
import json

import pytest
from fastapi.testclient import TestClient

from aiops_platform.api.deps import get_knowledge_embedder, get_knowledge_store
from aiops_platform.config import get_settings
from aiops_platform.main import app
from aiops_platform.modules.conversation.rag import build_relevance_prompt, is_relevant
from aiops_platform.modules.diagnosis.llm import MockLLM, get_llm
from aiops_platform.modules.knowledge import FakeEmbedder, InMemoryVectorStore
from aiops_platform.modules.knowledge.types import EmbeddedChunk, SearchHit


class JudgeLLM:
    """伪 LLM：complete 返回判定结论，stream 返回答案并记录是否被调用。"""

    def __init__(self, verdict: str = "YES", answer: str = "连接池耗尽时应检查 processlist。", fail: bool = False):
        self.verdict = verdict
        self.answer = answer
        self.fail = fail
        self.complete_calls: list[str] = []
        self.stream_calls = 0

    def complete(self, prompt: str, system: str | None = None) -> str:
        if self.fail:
            raise RuntimeError("judge unavailable")
        self.complete_calls.append(prompt)
        return self.verdict

    def stream(self, prompt: str, system: str | None = None):
        self.stream_calls += 1
        yield self.answer


@pytest.fixture
def gate_env():
    store = InMemoryVectorStore()
    emb = FakeEmbedder()
    llm = JudgeLLM()
    app.dependency_overrides[get_knowledge_store] = lambda: store
    app.dependency_overrides[get_knowledge_embedder] = lambda: emb
    app.dependency_overrides[get_llm] = lambda: llm
    settings = get_settings()
    saved = (
        settings.knowledge_min_score,
        settings.knowledge_relative_score,
        settings.llm_api_key,
        settings.knowledge_relevance_gate,
    )
    settings.knowledge_min_score = 0.0
    settings.knowledge_relative_score = 0.0
    settings.llm_api_key = "test-key"
    settings.knowledge_relevance_gate = True
    try:
        with TestClient(app) as c:
            yield c, store, emb, llm
    finally:
        (
            settings.knowledge_min_score,
            settings.knowledge_relative_score,
            settings.llm_api_key,
            settings.knowledge_relevance_gate,
        ) = saved
        app.dependency_overrides.clear()


def _seed(store, emb, text: str = "数据库连接池耗尽时应检查 processlist 与连接池配置。") -> None:
    vec = emb.embed([text])[0]
    store.upsert([EmbeddedChunk(doc_id="kdoc_1", chunk_index=0, text=text, vector=vec, source="runbook.md")])


def _events(raw: str) -> list[dict]:
    out, cur = [], {}
    for line in raw.splitlines():
        if line.startswith("event: "):
            cur["event"] = line[7:].strip()
        elif line.startswith("data: "):
            cur["data"] = line[6:]
        elif line == "" and cur:
            out.append(cur)
            cur = {}
    if cur:
        out.append(cur)
    return out


def _answer(events: list[dict]) -> str:
    return "".join(json.loads(e["data"])["text"] for e in events if e.get("event") == "delta")


def _refs(events: list[dict]) -> list[dict]:
    for e in events:
        if e.get("event") == "done":
            return json.loads(e["data"]).get("references", [])
    return []


def test_is_relevant_parsing_and_mock_skip():
    hit = SearchHit(text="连接池耗尽时检查 processlist。", score=0.8, doc_id="d", source="s", chunk_index=0)
    assert is_relevant("连接池满了怎么办", [hit], JudgeLLM("NO")) is False
    assert is_relevant("连接池满了怎么办", [hit], JudgeLLM("YES")) is True
    # 无 key 的 MockLLM 不参与判定，直接放行
    assert is_relevant("连接池满了怎么办", [hit], MockLLM()) is True
    # 片段为空时无需判定
    assert is_relevant("连接池满了怎么办", [], JudgeLLM("NO")) is True


def test_relevance_prompt_limits_and_truncates():
    hits = [
        SearchHit(text=f"HEAD{i}" + "甲" * 600 + f"TAIL{i}", score=0.9 - i * 0.1, doc_id=f"d{i}", source=f"s{i}", chunk_index=0)
        for i in range(6)
    ]
    prompt = build_relevance_prompt("JVM 如何调参", hits)
    assert "JVM 如何调参" in prompt
    assert "TAIL0" not in prompt, "单条片段应截断，避免判定 prompt 膨胀"
    assert "HEAD4" in prompt
    assert "HEAD5" not in prompt, "最多携带 5 条片段"


def test_judge_no_returns_fallback_and_skips_stream(gate_env):
    client, store, emb, llm = gate_env
    llm.verdict = "NO"
    _seed(store, emb)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "JVM 如何调参"})
    assert r.status_code == 200, r.text
    events = _events(r.text)
    assert "未找到" in _answer(events)
    assert _refs(events) == []
    assert llm.stream_calls == 0, "判定为不相关时不应调用生成"
    assert llm.complete_calls, "应先调用判定"


def test_judge_yes_answers_with_references(gate_env):
    client, store, emb, llm = gate_env
    llm.verdict = "YES"
    _seed(store, emb)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})
    events = _events(r.text)
    assert _answer(events) == llm.answer
    assert _refs(events) and _refs(events)[0]["source"] == "runbook.md"
    assert llm.stream_calls == 1


def test_judge_failure_fails_open(gate_env):
    client, store, emb, llm = gate_env
    llm.fail = True
    _seed(store, emb)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "连接池满了怎么办"})
    events = _events(r.text)
    assert _answer(events) == llm.answer
    assert llm.stream_calls == 1


def test_gate_disabled_skips_judge(gate_env):
    client, store, emb, llm = gate_env
    llm.verdict = "NO"
    get_settings().knowledge_relevance_gate = False
    _seed(store, emb)

    conv = client.post("/api/chat/conversations").json()
    r = client.post(f"/api/chat/conversations/{conv['conversation_id']}/messages", json={"content": "JVM 如何调参"})
    events = _events(r.text)
    assert _answer(events) == llm.answer
    assert llm.complete_calls == []
    assert llm.stream_calls == 1
