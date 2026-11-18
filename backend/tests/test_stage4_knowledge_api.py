"""Stage 4 Task 4：知识管理 API（导入 / 检索 / 删除 / 列表）。对应 TR-4.1..4.4。

通过 dependency_overrides 注入 InMemoryVectorStore + FakeEmbedder，离线不依赖真实 Qdrant。
"""
import pytest
from fastapi.testclient import TestClient

from aiops_platform.api.deps import get_knowledge_embedder, get_knowledge_store
from aiops_platform.db.models_knowledge import KnowledgeDocument
from aiops_platform.db.session import get_session_factory
from aiops_platform.main import app
from aiops_platform.modules.knowledge import FakeEmbedder, InMemoryVectorStore


@pytest.fixture
def kb_client():
    store = InMemoryVectorStore()
    emb = FakeEmbedder()
    app.dependency_overrides[get_knowledge_store] = lambda: store
    app.dependency_overrides[get_knowledge_embedder] = lambda: emb
    with TestClient(app) as c:
        yield c, store
    app.dependency_overrides.clear()


def _import(client, title="连接池手册", content="数据库连接池耗尽排查。连接数打满时检查 processlist 与连接池配置。", source="a.md"):
    r = client.post("/api/knowledge/documents", json={"title": title, "content": content, "source": source})
    assert r.status_code == 201, r.text
    return r.json()


# ---------- TR-4.1：导入落库 + 向量点可回读 ----------

def test_tr4_1_import_creates_db_record_and_vectors(kb_client):
    client, store = kb_client
    doc = _import(client)
    assert doc["doc_id"].startswith("kdoc_")
    assert doc["chunk_count"] >= 1
    assert doc["title"] == "连接池手册"
    assert doc["source"] == "a.md"
    assert doc["content_hash"]  # 非空

    # DB 有记录（直接查库）
    db = get_session_factory()()
    try:
        row = db.get(KnowledgeDocument, doc["doc_id"])
        assert row is not None
        assert row.title == "连接池手册"
        assert row.chunk_count >= 1
    finally:
        db.close()

    # 向量库有对应点
    assert store.count() >= 1
    # 可回读：GET 列表包含该文档
    listed = client.get("/api/knowledge/documents").json()
    assert listed["total"] >= 1
    assert any(d["doc_id"] == doc["doc_id"] for d in listed["items"])


# ---------- TR-4.2：检索结构 + 错误查询参数走统一错误处理 ----------

def test_tr4_2_search_structure_and_bad_query(kb_client):
    client, _ = kb_client
    _import(client)

    r = client.get("/api/knowledge/search", params={"q": "连接池", "top_k": 3})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["query"] == "连接池"
    assert isinstance(body["total"], int)
    assert isinstance(body["hits"], list)
    for h in body["hits"]:
        # AC-2 返回结构齐全
        assert "text" in h and "score" in h and "doc_id" in h
        assert "source" in h and "chunk_index" in h

    # 空查询 q → 平台统一错误（400 + error 信封）
    bad = client.get("/api/knowledge/search", params={"q": ""})
    assert bad.status_code == 400
    err = bad.json()["error"]
    assert err["error_code"] == "KNOWLEDGE_QUERY_EMPTY"
    assert err["error_category"] == "VALIDATION_ERROR"

    # 空内容导入 → 平台统一错误（400）
    empty = client.post("/api/knowledge/documents", json={"title": "x", "content": "   "})
    assert empty.status_code == 400
    assert empty.json()["error"]["error_code"] == "KNOWLEDGE_CONTENT_EMPTY"


# ---------- TR-4.3：删除后 DB 与向量库同步清除 ----------

def test_tr4_3_delete_removes_db_and_vectors(kb_client):
    client, store = kb_client
    doc = _import(client, source="del.md")
    assert store.count() >= 1

    r = client.delete(f"/api/knowledge/documents/{doc['doc_id']}")
    assert r.status_code == 200
    assert r.json()["deleted"] is True

    # DB 清除
    db = get_session_factory()()
    try:
        assert db.get(KnowledgeDocument, doc["doc_id"]) is None
    finally:
        db.close()
    # 向量库清除
    assert store.count() == 0
    # 再检索无该文档
    body = client.get("/api/knowledge/search", params={"q": "连接池"}).json()
    assert all(h["doc_id"] != doc["doc_id"] for h in body["hits"])

    # 删除不存在 → 404 平台错误
    notfound = client.delete("/api/knowledge/documents/kdoc_nope")
    assert notfound.status_code == 404
    assert "error" in notfound.json()


# ---------- TR-4.4：空库检索不报错 ----------

def test_tr4_4_empty_library_search_safe(kb_client):
    client, store = kb_client
    assert store.count() == 0
    r = client.get("/api/knowledge/search", params={"q": "anything"})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0
    assert body["hits"] == []
