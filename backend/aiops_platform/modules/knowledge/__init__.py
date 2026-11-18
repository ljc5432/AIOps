"""M5 故障知识库与 RAG。"""
from .chunking import build_chunks, chunk_text
from .collection import ensure_collection, ensure_default_collection, get_qdrant_client
from .embeddings import Embedder, FakeEmbedder, SentenceTransformerEmbedder, get_embedder, get_embedding_dim
from .extraction import normalize_text, read_text_file
from .store import InMemoryVectorStore, QdrantVectorStore, VectorStore, get_vector_store
from .types import EmbeddedChunk, SearchHit, TextChunk

__all__ = [
    "build_chunks",
    "chunk_text",
    "ensure_collection",
    "ensure_default_collection",
    "get_qdrant_client",
    "Embedder",
    "FakeEmbedder",
    "SentenceTransformerEmbedder",
    "get_embedder",
    "get_embedding_dim",
    "normalize_text",
    "read_text_file",
    "InMemoryVectorStore",
    "QdrantVectorStore",
    "VectorStore",
    "get_vector_store",
    "EmbeddedChunk",
    "SearchHit",
    "TextChunk",
]
