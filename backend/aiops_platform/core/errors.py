"""统一错误对象与 FastAPI 异常处理，见 0.4 §6。"""
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError, TimeoutError as PoolTimeoutError
from ..config import get_settings

from .enums import ErrorCategory


class PlatformError(Exception):
    """跨模块边界传递的统一错误。"""

    def __init__(
        self,
        error_code: str,
        message: str,
        *,
        category: ErrorCategory = ErrorCategory.EXECUTION_ERROR,
        retryable: bool = False,
        stage: str | None = None,
        task_id: str | None = None,
        correlation_id: str | None = None,
        cause_code: str | None = None,
        details: dict | None = None,
        http_status: int = 400,
        headers: dict[str, str] | None = None,
    ):
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.category = category
        self.retryable = retryable
        self.stage = stage
        self.task_id = task_id
        self.correlation_id = correlation_id
        self.cause_code = cause_code
        self.details = details or {}
        self.http_status = http_status
        self.headers = headers

    def to_dict(self) -> dict:
        return {
            "error_code": self.error_code,
            "error_category": self.category.value,
            "message": self.message,
            "stage": self.stage,
            "retryable": self.retryable,
            "task_id": self.task_id,
            "correlation_id": self.correlation_id,
            "cause_code": self.cause_code,
            "details": self.details,
        }


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(OperationalError)
    @app.exception_handler(PoolTimeoutError)
    async def _database_unavailable(_: Request, exc: Exception):
        err = PlatformError("DATABASE_BUSY", "服务暂时繁忙，请稍后重试", category=ErrorCategory.DEPENDENCY_ERROR,
                            retryable=True, http_status=503)
        return JSONResponse(status_code=503, content={"error": err.to_dict()},
                            headers={"Retry-After": str(get_settings().task_retry_after_seconds)})

    @app.exception_handler(PlatformError)
    async def _platform_error(_: Request, exc: PlatformError):
        return JSONResponse(status_code=exc.http_status, content={"error": exc.to_dict()}, headers=exc.headers)

    @app.exception_handler(Exception)
    async def _unhandled(_: Request, exc: Exception):
        err = PlatformError(
            error_code="INTERNAL_ERROR",
            message="服务内部错误",
            category=ErrorCategory.UNKNOWN_ERROR,
            http_status=500,
        )
        return JSONResponse(status_code=500, content={"error": err.to_dict()})
