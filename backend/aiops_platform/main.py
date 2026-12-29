"""FastAPI 应用入口。"""
import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routers import (
    auth,
    chat,
    correlation,
    datasets,
    detection,
    diagnosis,
    health,
    knowledge,
    metrics,
    overview,
    tasks,
)
from .api.deps import get_current_user
from .api.routers.auth import ensure_initial_admin
from .db.session import get_session_factory
from .config import get_settings
from .core.errors import register_exception_handlers
from .core.logging import RequestIdMiddleware, setup_logging
from .core.metrics import PrometheusMiddleware
from .core.upload_limit import UploadLimitMiddleware
from .db.migrate import run_migrations
from .modules.knowledge.collection import (
    ensure_collection,
    get_qdrant_client,
    validate_collection_dim,
)
from .modules.knowledge.embeddings import warmup_embedder

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 生产：Alembic 迁移（新库建表；存量 create_all 库自动认领基线）。
    # 测试：create_all —— sqlite 内存库跨 TestClient 共享且被反复清数据，
    # adopt 分支会误判为存量库；迁移正确性由生产启动与独立迁移验证保证。
    settings = get_settings()
    if settings.app_env == "test":
        from .db.session import init_db

        init_db()
    else:
        run_migrations()
    # 首次启动创建初始 admin（users 表非空则跳过）
    with get_session_factory()() as db:
        ensure_initial_admin(db)
    # 真实嵌入模式：启动预热并校验维度，避免首轮问答承担模型加载与错维风险。
    # fake / auto 跳过（测试与离线环境不加载模型，auto 仍在首次调用时惰性加载）。
    if (settings.embedding_provider or "").lower() == "sentence":
        dim = warmup_embedder()
        try:
            client = get_qdrant_client()
            ensure_collection(client, settings.qdrant_collection, dim)
            validate_collection_dim(client, settings.qdrant_collection, dim)
            logger.info(
                "embedding 预热完成: dim=%s model=%s",
                dim,
                settings.embedding_model_path or settings.embedding_model,
            )
        except RuntimeError:
            raise
        except Exception as exc:  # Qdrant 暂不可用不阻断启动，检索时会再次报错
            logger.warning("Qdrant 维度校验跳过（连接失败）: %s", exc)
    yield


def create_app() -> FastAPI:
    # uvicorn 只配置自身 logger，应用 logger 默认被 root 的 WARNING 级别吞掉
    setup_logging()
    settings = get_settings()
    # 生产关闭交互式文档与 OpenAPI，减少未认证的接口暴露面
    expose_docs = settings.app_env != "prod"
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    # 后添加的中间件在外层：请求 ID 先建立上下文，再进入指标采集与业务路由
    app.add_middleware(PrometheusMiddleware)
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(UploadLimitMiddleware)
    app.include_router(health.router)
    app.include_router(metrics.router)
    app.include_router(auth.router)
    # 业务接口统一要求认证（health/auth 除外）
    protected = [Depends(get_current_user)]
    app.include_router(tasks.router, dependencies=protected)
    app.include_router(datasets.router, dependencies=protected)
    app.include_router(detection.router, dependencies=protected)
    app.include_router(correlation.router, dependencies=protected)
    app.include_router(knowledge.router, dependencies=protected)
    app.include_router(diagnosis.router, dependencies=protected)
    app.include_router(chat.router, dependencies=protected)
    app.include_router(overview.router, dependencies=protected)
    return app


app = create_app()
