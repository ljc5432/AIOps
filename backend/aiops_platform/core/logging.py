"""结构化 JSON 日志与请求/任务上下文。

生产（LOG_FORMAT=json）输出单行 JSON，便于日志采集；本地默认保持可读文本。
request_id / task_id 通过 contextvars 传递，由 Formatter 自动附加。
"""
from __future__ import annotations

import json
import logging
import sys
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

from ..config import get_settings

request_id_var: ContextVar[str] = ContextVar("request_id", default="")
task_id_var: ContextVar[str] = ContextVar("task_id", default="")

_TEXT_FORMAT = "%(levelname)s:     %(name)s - %(message)s"


class JsonFormatter(logging.Formatter):
    """单行 JSON：timestamp/level/logger/message + 可选 request_id/task_id/exception。"""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, str] = {
            "timestamp": datetime.fromtimestamp(record.created, tz=timezone.utc)
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        request_id = request_id_var.get()
        if request_id:
            payload["request_id"] = request_id
        task_id = task_id_var.get()
        if task_id:
            payload["task_id"] = task_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False)


def setup_logging() -> None:
    """按 LOG_FORMAT 配置根日志；已存在 handler 时不重复添加（兼容 uvicorn/pytest）。"""
    settings = get_settings()
    if (settings.log_format or "").lower() == "json":
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        logging.basicConfig(level=logging.INFO, handlers=[handler])
    else:
        logging.basicConfig(level=logging.INFO, format=_TEXT_FORMAT)


class RequestIdMiddleware(BaseHTTPMiddleware):
    """为每个请求生成/透传 X-Request-ID，并写入日志上下文。"""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:16]
        token = request_id_var.set(request_id)
        try:
            response = await call_next(request)
        finally:
            request_id_var.reset(token)
        response.headers["X-Request-ID"] = request_id
        return response
