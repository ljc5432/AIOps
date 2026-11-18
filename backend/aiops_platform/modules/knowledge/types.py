"""M5 领域数据类型：文本片段 / 已向量化片段 / 检索命中。

纯数据结构，不依赖 DB session 与 HTTP，便于单测。
"""
from dataclasses import dataclass


@dataclass
class TextChunk:
    """切分后的文本片段，附带来源引用（doc_id + chunk_index）。"""

    doc_id: str
    chunk_index: int
    text: str
    source: str | None = None


@dataclass
class EmbeddedChunk:
    """已向量化的片段：TextChunk + 向量，供 VectorStore.upsert 消费。"""

    doc_id: str
    chunk_index: int
    text: str
    vector: list[float]
    source: str | None = None


@dataclass
class SearchHit:
    """检索命中：文本片段 + 相似度分数 + 来源引用（AC-2 返回结构）。"""

    text: str
    score: float
    doc_id: str
    source: str | None = None
    chunk_index: int | None = None
