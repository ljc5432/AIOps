"""Qdrant collection 管理：幂等创建 + 客户端工厂。

集合 schema：
- 单一向量集合，维度 = settings.embedding_dim（默认 512，bge-small-zh-v1.5）。
- 距离度量 Cosine。
- payload 字段约定：doc_id / chunk_index / text / source（写入侧保证，见 M5 store）。

client 为鸭子类型：需具备 collection_exists(name) -> bool 与
create_collection(name, vectors_config=...) -> bool，便于单测注入 stub、
不依赖真实 Qdrant 进程。
"""
from qdrant_client import QdrantClient
from qdrant_client.http.models import Distance, VectorParams

from ...config import get_settings


def get_qdrant_client() -> QdrantClient:
    """按配置构造 Qdrant 客户端（本地无 key 时 api_key 传 None）。

    ``trust_env=False``：Qdrant 始终是内部服务（localhost / 容器服务名 / 内网集群），
    禁止经环境或系统代理转发 —— 否则本机 ::1 上的代理会把 localhost 解析导到 502。
    """
    settings = get_settings()
    return QdrantClient(
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key or None,
        trust_env=False,
        check_compatibility=False,
    )


def ensure_collection(client, collection_name: str, dim: int) -> bool:
    """幂等创建向量集合：已存在则跳过，返回是否本次新建。"""
    if client.collection_exists(collection_name):
        return False
    client.create_collection(
        collection_name=collection_name,
        vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
    )
    return True


def ensure_default_collection(client=None) -> bool:
    """便捷入口：按配置创建默认集合（启动 / 导入前调用）。"""
    settings = get_settings()
    client = client or get_qdrant_client()
    return ensure_collection(client, settings.qdrant_collection, settings.embedding_dim)


def validate_collection_dim(client, collection_name: str, dim: int) -> int:
    """校验集合向量维度与当前嵌入模型一致；不一致直接失败，避免检索错维向量。"""
    if not client.collection_exists(collection_name):
        return dim
    info = client.get_collection(collection_name)
    actual = int(info.config.params.vectors.size)
    if actual != dim:
        raise RuntimeError(
            f"Qdrant 集合 {collection_name} 维度为 {actual}，与当前嵌入模型 {dim} 不一致；"
            "请删除该集合并重新导入知识文档"
        )
    return dim
