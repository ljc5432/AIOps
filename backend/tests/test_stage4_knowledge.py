"""Stage 4 Task 3：M5 解析/切分/向量化/检索纯函数 + 单测。

对应 TR-3.1 .. TR-3.5。结构测试用 FakeEmbedder + InMemoryVectorStore（离线）；
TR-3.1 语义相关性用真实本地 bge 嵌入，模型不可加载时 skip。
"""
import numpy as np
import pytest

from aiops_platform.modules.knowledge import (
    FakeEmbedder,
    InMemoryVectorStore,
    build_chunks,
    chunk_text,
)
from aiops_platform.modules.knowledge.embeddings import get_embedder
from aiops_platform.modules.knowledge.types import EmbeddedChunk


# ---------- 共用夹具 ----------

@pytest.fixture(scope="module")
def real_embedder():
    """真实本地嵌入器；模型不可加载时跳过该模块的语义测试。"""
    try:
        return get_embedder()
    except Exception as e:  # noqa: BLE001
        pytest.skip(f"local embedding model unavailable, skip semantic test: {e}")


def _embed_chunks(embedder, chunks) -> list[EmbeddedChunk]:
    """把 TextChunk 列表 + embedder 转成 EmbeddedChunk 列表。"""
    vecs = embedder.embed([c.text for c in chunks])
    return [
        EmbeddedChunk(
            doc_id=c.doc_id,
            chunk_index=c.chunk_index,
            text=c.text,
            vector=v,
            source=c.source,
        )
        for c, v in zip(chunks, vecs)
    ]


# ---------- TR-3.5：切分保留来源 + overlap 生效 ----------

_LONG_TEXT = (
    "数据库连接池耗尽是常见故障。当活跃连接数达到上限时，新请求会被拒绝。"
    "排查时先执行 show processlist 查看当前连接，再核对连接池的 maximumPoolSize 配置。"
    "若存在连接泄漏，需在 finally 中确保 close。慢查询也会长期占用连接，需要优化 SQL 与索引。"
    "订单服务超时可能源于下游支付接口变慢。此时应检查熔断器状态与线程池占用。"
    "通过分布式 trace 定位最慢的调用环节，必要时对非核心链路做降级。"
)


def test_tr3_5_chunking_preserves_doc_id_and_chunk_index():
    """TR-3.5：每片保留 doc_id 与连续 chunk_index，source 透传。"""
    chunks = build_chunks("doc_x", _LONG_TEXT, source="runbook.md", chunk_size=24, chunk_overlap=6)
    assert len(chunks) >= 2
    assert [c.chunk_index for c in chunks] == list(range(len(chunks)))
    assert all(c.doc_id == "doc_x" for c in chunks)
    assert all(c.source == "runbook.md" for c in chunks)


def test_tr3_5_overlap_takes_effect():
    """TR-3.5：overlap 参数生效 —— 相邻片段共享内容，总字符数因重复计入而增大。"""
    no_ov = chunk_text(_LONG_TEXT, chunk_size=24, chunk_overlap=0)
    with_ov = chunk_text(_LONG_TEXT, chunk_size=24, chunk_overlap=12)
    assert len(no_ov) >= 2 and len(with_ov) >= 2
    # overlap 把重叠区域同时计入两片 → 总字符数严格大于无重叠
    assert sum(len(c) for c in with_ov) > sum(len(c) for c in no_ov), "overlap 未使内容重复"
    # 直接证据：存在相邻片段共享 ≥2 字符的内容
    shared = False
    for i in range(len(with_ov) - 1):
        a, b = with_ov[i], with_ov[i + 1]
        for k in range(min(len(a), len(b)), 1, -1):
            if a[-k:] == b[:k]:
                shared = True
                break
        if shared:
            break
    assert shared, "overlap>0 但相邻片段无共享内容"


def test_chunk_text_empty_returns_empty():
    assert chunk_text("") == []
    assert build_chunks("doc_e", "") == []


# ---------- FakeEmbedder 确定性（结构测试基础） ----------

def test_fake_embedder_deterministic_and_dim():
    emb = FakeEmbedder(dim=512)
    a = emb.embed(["hello world"])
    b = emb.embed(["hello world"])
    assert emb.dim == 512
    assert len(a[0]) == 512
    assert a[0] == b[0]  # 同文本恒等
    # 非零且近似单位向量（FakeEmbedder 做了 L2 归一化）
    assert np.linalg.norm(a[0]) == pytest.approx(1.0, abs=1e-6)


# ---------- TR-3.3：空库检索不抛错 ----------

def test_tr3_3_empty_collection_returns_empty():
    store = InMemoryVectorStore()
    assert store.count() == 0
    hits = store.search([0.1] * 512, top_k=5)
    assert hits == []
    # 删除不存在的文档也不抛错
    assert store.delete_by_doc("nonexistent") == 0


# ---------- TR-3.4：命中 payload 来源完整 ----------

def test_tr3_4_hit_payload_complete():
    emb = FakeEmbedder()
    chunks = build_chunks("doc_a", _LONG_TEXT, source="kb/a.md", chunk_size=40, chunk_overlap=8)
    store = InMemoryVectorStore()
    store.upsert(_embed_chunks(emb, chunks))

    hits = store.search(emb.embed(["连接池"])[0], top_k=10)
    assert hits
    for h in hits:
        assert h.doc_id == "doc_a"
        assert h.chunk_index is not None and isinstance(h.chunk_index, int)
        assert h.text  # 非空
        assert h.source == "kb/a.md"
        assert isinstance(h.score, float)


# ---------- TR-3.2：删除后检索不再含该文档 ----------

def test_tr3_2_delete_removes_all_chunks_of_doc():
    emb = FakeEmbedder()
    chunks_a = build_chunks("doc_a", _LONG_TEXT, source="a.md", chunk_size=40, chunk_overlap=8)
    chunks_b = build_chunks("doc_b", _LONG_TEXT[:120], source="b.md", chunk_size=40, chunk_overlap=8)
    assert len(chunks_a) >= 2 and len(chunks_b) >= 1

    store = InMemoryVectorStore()
    store.upsert(_embed_chunks(emb, chunks_a) + _embed_chunks(emb, chunks_b))
    assert store.count() == len(chunks_a) + len(chunks_b)

    deleted = store.delete_by_doc("doc_b")
    assert deleted == len(chunks_b)
    assert store.count() == len(chunks_a)

    hits = store.search(emb.embed(["连接池"])[0], top_k=50)
    assert hits
    assert all(h.doc_id == "doc_a" for h in hits), "删除后仍命中 doc_b"
    # 重复删除幂等
    assert store.delete_by_doc("doc_b") == 0


# ---------- TR-3.1：语义检索命中正确主题文档（真实嵌入） ----------

_CORPUS = {
    "doc_db_pool": (
        "数据库连接池耗尽排查手册。当应用报 Too many connections 或连接数打满时，"
        "通常是连接池 maximumPoolSize 配置过小或连接泄漏。执行 show processlist 查看活跃连接，"
        "确认是否存在未关闭的连接（需在 finally 中 close）。短 term 扩容连接池上限，"
        "长期需修复连接泄漏与慢查询，优化 SQL 与索引。"
    ),
    "doc_order_timeout": (
        "订单服务超时排查手册。订单接口 RT 升高、超时错误增多时，先看下游支付/库存的响应时间与错误率，"
        "检查熔断器是否打开、线程池是否耗尽。通过分布式 trace 定位慢调用环节，"
        "扩容或限流下游，必要时降级非核心链路。"
    ),
    "doc_disk_full": (
        "磁盘满排查手册。磁盘使用率 100% 导致写入失败。用 du -sh 定位大目录，"
        "常见为日志膨胀（未配置滚动）、临时文件未清理、数据库 binlog 未过期。"
        "配置 logrotate 日志滚动，清理历史日志与临时文件，扩容磁盘。"
    ),
}


def test_tr3_1_semantic_search_hits_correct_topic(real_embedder):
    """TR-3.1 / AC-2：自然语言查询 top 命中对应主题文档，分数高于无关文档。"""
    store = InMemoryVectorStore()
    embedded: dict[str, list[EmbeddedChunk]] = {}
    for doc_id, text in _CORPUS.items():
        chunks = build_chunks(doc_id, text, source=f"{doc_id}.md", chunk_size=512, chunk_overlap=64)
        em = _embed_chunks(real_embedder, chunks)
        store.upsert(em)
        embedded[doc_id] = em

    q = "数据库连接打满了怎么办"
    qvec = real_embedder.embed([q])[0]
    hits = store.search(qvec, top_k=10)

    assert hits, "检索结果为空"
    assert hits[0].doc_id == "doc_db_pool", f"top1 应为 doc_db_pool, 实际 {hits[0].doc_id}"

    # 相关文档最高分 > 每个无关文档最高分
    best: dict[str, float] = {}
    for h in hits:
        best[h.doc_id] = max(best.get(h.doc_id, -1.0), h.score)
    assert best["doc_db_pool"] > best.get("doc_order_timeout", -1.0)
    assert best["doc_db_pool"] > best.get("doc_disk_full", -1.0)
    assert best["doc_db_pool"] > 0.3  # 相似度显著为正
