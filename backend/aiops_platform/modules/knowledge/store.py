"""向量存储：可注入接口 + 内存实现（测试/离线）+ Qdrant 实现（线上）。

接口与 HTTP / DB 解耦：InMemoryVectorStore 纯 numpy，使 M5 检索逻辑可离线单测；
QdrantVectorStore 为线上实现，构造时幂等 ensure_collection。
"""
from __future__ import annotations

import uuid
from typing import Protocol

import numpy as np
from qdrant_client.http.models import FieldCondition, Filter, MatchValue, PointStruct

from ...config import get_settings
from .collection import ensure_collection, get_qdrant_client
from .types import EmbeddedChunk, SearchHit


class VectorStore(Protocol):
    def upsert(self, chunks: list[EmbeddedChunk]) -> int: ...

    def search(self, query_vector: list[float], top_k: int = 5) -> list[SearchHit]: ...

    def delete_by_doc(self, doc_id: str) -> int: ...

    def count(self) -> int: ...


class InMemoryVectorStore:
    """纯内存向量存储（numpy cosine），用于离线单测与无 Qdrant 环境。"""

    def __init__(self) -> None:
        self._points: list[dict] = []

    def upsert(self, chunks: list[EmbeddedChunk]) -> int:
        n = 0
        for c in chunks:
            # 幂等：同 doc_id + chunk_index 替换旧点
            self._points = [
                p
                for p in self._points
                if not (p["doc_id"] == c.doc_id and p["chunk_index"] == c.chunk_index)
            ]
            self._points.append(
                {
                    "vector": np.asarray(c.vector, dtype=float),
                    "doc_id": c.doc_id,
                    "chunk_index": c.chunk_index,
                    "text": c.text,
                    "source": c.source,
                }
            )
            n += 1
        return n

    def search(self, query_vector: list[float], top_k: int = 5) -> list[SearchHit]:
        if not self._points or top_k <= 0:
            return []
        q = np.asarray(query_vector, dtype=float)
        qn = float(np.linalg.norm(q))
        if qn == 0:
            return []
        scored: list[tuple[float, dict]] = []
        for p in self._points:
            v = p["vector"]
            denom = qn * float(np.linalg.norm(v))
            score = float(np.dot(q, v) / denom) if denom > 0 else 0.0
            scored.append((score, p))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            SearchHit(
                text=p["text"],
                score=s,
                doc_id=p["doc_id"],
                source=p["source"],
                chunk_index=p["chunk_index"],
            )
            for s, p in scored[:top_k]
        ]

    def delete_by_doc(self, doc_id: str) -> int:
        before = len(self._points)
        self._points = [p for p in self._points if p["doc_id"] != doc_id]
        return before - len(self._points)

    def count(self) -> int:
        return len(self._points)


class QdrantVectorStore:
    """Qdrant 线上向量存储；构造时幂等创建集合。"""

    def __init__(self, client=None, collection_name: str | None = None, dim: int | None = None):
        settings = get_settings()
        self._client = client or get_qdrant_client()
        self._collection = collection_name or settings.qdrant_collection
        self._dim = dim or settings.embedding_dim
        ensure_collection(self._client, self._collection, self._dim)

    # 固定命名空间：把 (doc_id, chunk_index) 派生为确定性 UUID，保证幂等 upsert
    _POINT_ID_NS = uuid.UUID("6f5d3a5b-1c9e-4a7b-8d2e-3f6a1b0c9d8e")

    @classmethod
    def _point_id(cls, doc_id: str, chunk_index: int) -> str:
        # Qdrant 要求 point id 为无符号整数或 UUID；doc_id 形如 kdoc_xxx 不是合法 UUID，
        # 故用 uuid5 派生确定性 UUID（同 doc_id + chunk_index → 同 id，重导入覆盖而非新增）。
        return str(uuid.uuid5(cls._POINT_ID_NS, f"{doc_id}:{chunk_index}"))

    def upsert(self, chunks: list[EmbeddedChunk]) -> int:
        if not chunks:
            return 0
        points = [
            PointStruct(
                id=self._point_id(c.doc_id, c.chunk_index),
                vector=c.vector,
                payload={
                    "doc_id": c.doc_id,
                    "chunk_index": c.chunk_index,
                    "text": c.text,
                    "source": c.source,
                },
            )
            for c in chunks
        ]
        self._client.upsert(collection_name=self._collection, points=points)
        return len(points)

    def search(self, query_vector: list[float], top_k: int = 5) -> list[SearchHit]:
        if top_k <= 0:
            return []
        # qdrant-client 1.12+ 以 query_points 取代 search
        res = self._client.query_points(
            collection_name=self._collection,
            query=query_vector,
            limit=top_k,
            with_payload=True,
        )
        hits: list[SearchHit] = []
        for p in res.points:
            payload = p.payload or {}
            hits.append(
                SearchHit(
                    text=payload.get("text", ""),
                    score=float(p.score),
                    doc_id=payload.get("doc_id"),
                    source=payload.get("source"),
                    chunk_index=payload.get("chunk_index"),
                )
            )
        return hits

    def delete_by_doc(self, doc_id: str) -> int:
        before = self.count()
        self._client.delete(
            collection_name=self._collection,
            points_selector=Filter(must=[FieldCondition(key="doc_id", match=MatchValue(value=doc_id))]),
        )
        return before - self.count()

    def count(self) -> int:
        return int(self._client.count(collection_name=self._collection).count)


def get_vector_store(client=None) -> VectorStore:
    """默认线上向量存储（Qdrant）。测试请直接构造 InMemoryVectorStore 注入。"""
    return QdrantVectorStore(client=client)
