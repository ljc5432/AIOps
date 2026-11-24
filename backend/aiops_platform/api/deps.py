"""API 公共依赖。"""
from dataclasses import dataclass
from functools import lru_cache

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.security import decode_access_token
from ..db.models_user import User
from ..db.session import get_db
from ..modules.knowledge import Embedder, VectorStore, get_embedder, get_vector_store

__all__ = ["get_db", "get_knowledge_store", "get_knowledge_embedder", "get_current_user", "CurrentUser"]


@lru_cache(maxsize=1)
def _knowledge_store_singleton() -> VectorStore:
    return get_vector_store()


def get_knowledge_store() -> VectorStore:
    """线上向量存储依赖（进程单例）。测试可通过 dependency_overrides 注入 InMemoryVectorStore。"""
    return _knowledge_store_singleton()


def get_knowledge_embedder() -> Embedder:
    """嵌入器依赖（默认本地 sentence-transformers 单例）。测试可注入 FakeEmbedder。"""
    return get_embedder()


@dataclass(frozen=True)
class CurrentUser:
    username: str
    role: str


_ANONYMOUS = CurrentUser(username="anonymous", role="admin")


def get_current_user(request: Request, db: Session = Depends(get_db)) -> CurrentUser:
    """认证依赖：AUTH_ENABLED=false 时直接放行匿名管理员（本地/测试用）。

    开启时要求 `Authorization: Bearer <JWT>`，并回查用户仍然存在且启用，
    保证「改密/停用后旧 token 立即失效」的语义（用户不存在即拒绝）。
    """
    settings = get_settings()
    if not settings.auth_enabled:
        return _ANONYMOUS

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="缺少认证令牌",
            headers={"WWW-Authenticate": "Bearer"},
        )
    payload = decode_access_token(auth_header[len("Bearer "):], settings.jwt_secret_key)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="令牌无效或已过期",
            headers={"WWW-Authenticate": "Bearer"},
        )
    user = db.scalar(select(User).where(User.username == payload.get("sub")))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在或已停用",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return CurrentUser(username=user.username, role=user.role)
