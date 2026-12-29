"""数据库 engine / session 工厂。选 sync SQLAlchemy 2.x 以兼容 Celery。"""
from collections.abc import Generator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from ..config import get_settings


def _make_engine(database_url: str) -> Engine:
    if database_url.startswith("sqlite"):
        # 单连接共享，便于测试与跨线程访问内存库
        return create_engine(
            database_url,
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            future=True,
        )
    settings = get_settings()
    return create_engine(
        database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle,
        pool_timeout=settings.db_pool_timeout,
        future=True,
    )


_engine: Engine | None = None
_SessionLocal: sessionmaker | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = _make_engine(get_settings().database_url)
    return _engine


def get_session_factory() -> sessionmaker:
    global _SessionLocal
    if _SessionLocal is None:
        _SessionLocal = sessionmaker(bind=get_engine(), autoflush=False, autocommit=False, future=True)
    return _SessionLocal


def get_db() -> Generator[Session, None, None]:
    """FastAPI 依赖：提供一个数据库会话。"""
    db = get_session_factory()()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """创建所有表（开发/测试用；生产应使用迁移）。"""
    from . import (  # noqa: F401  确保模型注册到 metadata
        models,
        models_data,
        models_detection,
        models_correlation,
        models_knowledge,
        models_diagnosis,
        models_conversation,
        models_user,
    )

    Base = __import__("aiops_platform.db.base", fromlist=["Base"]).Base
    Base.metadata.create_all(bind=get_engine())


def persist(db: Session) -> None:
    """Managed task writes and its terminal state share one fenced commit."""
    if db.info.get("managed_task"):
        db.flush()
    else:
        db.commit()
