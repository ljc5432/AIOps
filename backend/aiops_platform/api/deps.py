"""API 公共依赖。"""
from functools import lru_cache

from ..db.session import get_db
from ..modules.knowledge import Embedder, VectorStore, get_embedder, get_vector_store

__all__ = ["get_db", "get_knowledge_store", "get_knowledge_embedder"]


@lru_cache(maxsize=1)
def _knowledge_store_singleton() -> VectorStore:
    return get_vector_store()


def get_knowledge_store() -> VectorStore:
    """线上向量存储依赖（进程单例）。测试可通过 dependency_overrides 注入 InMemoryVectorStore。"""
    return _knowledge_store_singleton()


def get_knowledge_embedder() -> Embedder:
    """嵌入器依赖（默认本地 sentence-transformers 单例）。测试可注入 FakeEmbedder。"""
    return get_embedder()
