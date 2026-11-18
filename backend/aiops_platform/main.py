"""FastAPI 应用入口。"""
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routers import chat, correlation, datasets, detection, diagnosis, health, knowledge, tasks
from .config import get_settings
from .core.errors import register_exception_handlers
from .db.session import init_db


@asynccontextmanager
async def lifespan(_: FastAPI):
    # 启动时建表（开发用；生产应使用迁移工具）
    init_db()
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        lifespan=lifespan,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(tasks.router)
    app.include_router(datasets.router)
    app.include_router(detection.router)
    app.include_router(correlation.router)
    app.include_router(knowledge.router)
    app.include_router(diagnosis.router)
    app.include_router(chat.router)
    return app


app = create_app()
