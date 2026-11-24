"""Prometheus 指标采集：HTTP / 任务 / LLM / 知识检索。

使用独立 CollectorRegistry，测试可通过 ``reset_metrics()`` 清零，互不污染。
调用方只依赖 ``record_*`` 辅助函数与 ``render_metrics()``，不直接持有指标对象。
"""
from __future__ import annotations

import time
from typing import Any

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request

_LATENCY_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10)
_TASK_BUCKETS = (0.1, 0.5, 1, 2, 5, 10, 30, 60, 300)
_HIT_BUCKETS = (1, 2, 3, 5, 8, 13)


def _build() -> tuple[CollectorRegistry, dict[str, Any]]:
    registry = CollectorRegistry()
    metrics: dict[str, Any] = {
        "http_requests": Counter(
            "http_requests_total",
            "HTTP 请求总数",
            ["method", "path", "status"],
            registry=registry,
        ),
        "http_duration": Histogram(
            "http_request_duration_seconds",
            "HTTP 请求耗时（秒）",
            ["method", "path"],
            buckets=_LATENCY_BUCKETS,
            registry=registry,
        ),
        "task_runs": Counter(
            "task_runs_total",
            "任务执行数",
            ["task_type", "status"],
            registry=registry,
        ),
        "task_duration": Histogram(
            "task_duration_seconds",
            "任务执行耗时（秒）",
            ["task_type"],
            buckets=_TASK_BUCKETS,
            registry=registry,
        ),
        "llm_requests": Counter(
            "llm_requests_total",
            "LLM 调用数",
            ["model", "operation", "status"],
            registry=registry,
        ),
        "llm_duration": Histogram(
            "llm_request_duration_seconds",
            "LLM 调用耗时（秒）",
            ["model", "operation"],
            buckets=_LATENCY_BUCKETS,
            registry=registry,
        ),
        "llm_tokens": Counter(
            "llm_tokens_total",
            "LLM token 用量",
            ["model", "token_type"],
            registry=registry,
        ),
        "knowledge_retrieval": Counter(
            "knowledge_retrieval_total",
            "知识库检索次数（按是否有命中）",
            ["result"],
            registry=registry,
        ),
        "knowledge_hits": Histogram(
            "knowledge_retrieval_hits",
            "单次知识检索命中的片段数",
            buckets=_HIT_BUCKETS,
            registry=registry,
        ),
    }
    return registry, metrics


_registry, _metrics = _build()


def reset_metrics() -> None:
    """重建注册表（仅用于测试隔离）。"""
    global _registry, _metrics
    _registry, _metrics = _build()


def render_metrics() -> bytes:
    return generate_latest(_registry)


def record_http_request(method: str, path: str, status: int, duration: float) -> None:
    _metrics["http_requests"].labels(method=method, path=path, status=str(status)).inc()
    _metrics["http_duration"].labels(method=method, path=path).observe(duration)


def record_task_run(task_type: str, status: str, duration: float) -> None:
    _metrics["task_runs"].labels(task_type=task_type, status=status).inc()
    _metrics["task_duration"].labels(task_type=task_type).observe(duration)


def record_llm_call(
    model: str,
    operation: str,
    status: str,
    duration: float,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
) -> None:
    _metrics["llm_requests"].labels(model=model, operation=operation, status=status).inc()
    _metrics["llm_duration"].labels(model=model, operation=operation).observe(duration)
    if prompt_tokens:
        _metrics["llm_tokens"].labels(model=model, token_type="prompt").inc(prompt_tokens)
    if completion_tokens:
        _metrics["llm_tokens"].labels(model=model, token_type="completion").inc(completion_tokens)


def record_knowledge_retrieval(hit_count: int) -> None:
    _metrics["knowledge_retrieval"].labels(result="hit" if hit_count else "miss").inc()
    _metrics["knowledge_hits"].observe(hit_count)


class PrometheusMiddleware(BaseHTTPMiddleware):
    """/metrics 自身不计入，避免抓取请求污染业务指标。路径用路由模板以控制标签基数。"""

    async def dispatch(self, request: Request, call_next):
        if request.url.path == "/metrics":
            return await call_next(request)
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            route = request.scope.get("route")
            path = getattr(route, "path", None) or "unmatched"
            record_http_request(request.method, path, status, time.perf_counter() - started)
