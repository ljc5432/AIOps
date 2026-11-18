"""Embedding 客户端：可注入接口 + 本地 sentence-transformers 实现 + 确定性 Fake。

接口可注入是 M6 离线可测 / M5 结构测试不依赖真实模型的关键（NFR-1 / FR-13）。
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
from typing import Protocol

import numpy as np

from ...config import get_settings


class Embedder(Protocol):
    @property
    def dim(self) -> int: ...

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class FakeEmbedder:
    """确定性伪嵌入：文本稳定哈希 → 投影 → L2 归一化。

    仅用于结构测试（不验证语义质量）；保证同文本恒等、非零、维度固定。
    """

    def __init__(self, dim: int = 512, seed: int = 20240517):
        self._dim = dim
        self._base_seed = seed

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            digest = hashlib.md5(t.encode("utf-8")).hexdigest()
            seed = int(digest[:8], 16) ^ self._base_seed
            rng = np.random.default_rng(seed)
            v = rng.standard_normal(self._dim)
            n = float(np.linalg.norm(v))
            v = v / n if n > 0 else v
            out.append(v.tolist())
        return out


class SentenceTransformerEmbedder:
    """本地 sentence-transformers 嵌入（默认 BAAI/bge-small-zh-v1.5，dim 512）。

    支持 EMBEDDING_MODEL_PATH 本地路径优先，便于离线/无外网环境。
    """

    def __init__(self, model_name: str | None = None, model_path: str | None = None):
        settings = get_settings()
        name = model_path or settings.embedding_model_path or model_name or settings.embedding_model
        from sentence_transformers import SentenceTransformer  # 延迟导入：未装时不影响结构测试

        self._model = SentenceTransformer(name)
        self._dim = self._resolve_dim()

    def _resolve_dim(self) -> int:
        for method in ("get_embedding_dimension", "get_sentence_embedding_dimension"):
            fn = getattr(self._model, method, None)
            if callable(fn):
                return int(fn())
        # 兜底：实际编码一次取维度
        v = self._model.encode(["dim probe"], show_progress_bar=False)
        return int(np.asarray(v).shape[-1])

    @property
    def dim(self) -> int:
        return self._dim

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        settings = get_settings()
        vecs = self._model.encode(
            texts,
            batch_size=settings.embedding_batch_size,
            normalize_embeddings=True,
            show_progress_bar=False,
            convert_to_numpy=True,
        )
        return [np.asarray(v).tolist() for v in vecs]


@lru_cache(maxsize=1)
def get_embedder() -> Embedder:
    """默认嵌入器（进程内单例）。

    由 EMBEDDING_PROVIDER 控制：
    - fake：直接用 FakeEmbedder（离线开箱可用，检索非空但无语义质量）；
    - sentence：用真实 SentenceTransformer（需模型可加载）；
    - auto：尝试 SentenceTransformer，加载失败自动降级 FakeEmbedder（本地开发默认）。
    """
    settings = get_settings()
    provider = (settings.embedding_provider or "auto").lower()
    if provider == "fake":
        return FakeEmbedder(dim=settings.embedding_dim)
    if provider == "sentence":
        return SentenceTransformerEmbedder()
    # auto
    try:
        return SentenceTransformerEmbedder()
    except Exception:
        return FakeEmbedder(dim=settings.embedding_dim)


def get_embedding_dim() -> int:
    return get_settings().embedding_dim
