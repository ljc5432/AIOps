"""Stage 4 任务：智能诊断编排（DIAGNOSIS）。

用 ``execute_managed_task`` 包裹 Task 5 诊断图：校验关联运行 → 执行图 → 持久化
``DiagnosisRun``（报告 JSON + 工具调用记录）。store/embedder/llm 通过模块级工厂解析，
测试可 monkeypatch 为内存/伪实现，不依赖真实 Qdrant / 网络 LLM（NFR-1）。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..db.session import persist

from ..core.enums import ErrorCategory, TaskStatus
from ..core.errors import PlatformError
from ..core.time import utcnow
from ..db.models import TaskRun
from ..db.models_correlation import CorrelationRun
from ..db.models_diagnosis import DiagnosisRun
from ..modules.diagnosis import run_diagnosis
from .base import execute_managed_task
from .celery_app import celery_app


def _resolve_store():
    from ..modules.knowledge import get_vector_store

    return get_vector_store()


def _resolve_embedder():
    from ..modules.knowledge import get_embedder

    return get_embedder()


def _resolve_llm():
    from ..modules.diagnosis import get_llm

    return get_llm()


def _diagnosis_business(db: Session, task: TaskRun) -> tuple[str | None, dict]:
    refs = task.input_refs or {}
    correlation_run_id = refs.get("correlation_run_id")
    if not correlation_run_id:
        raise PlatformError(
            "CORRELATION_RUN_ID_REQUIRED",
            "input_refs 缺少 correlation_run_id",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    crun = db.get(CorrelationRun, correlation_run_id)
    if crun is None:
        raise PlatformError(
            "CORRELATION_RUN_NOT_FOUND",
            f"关联运行不存在: {correlation_run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )

    # 执行诊断图（同一会话内只读消费 M3/M4 + 检索知识）
    final = run_diagnosis(
        correlation_run_id,
        db,
        _resolve_store(),
        _resolve_llm(),
        _resolve_embedder(),
    )
    if final.get("error"):
        raise PlatformError(
            "DIAGNOSIS_GRAPH_FAILED",
            final["error"],
            category=ErrorCategory.DEPENDENCY_ERROR,
            http_status=500,
        )

    report = final.get("report")
    # 仅在图成功后落库 DiagnosisRun，失败不产生半完成记录
    dr = DiagnosisRun(
        task_id=task.task_id,
        correlation_run_id=correlation_run_id,
        status=TaskStatus.SUCCEEDED.value,
        business_result_code=final.get("business_result_code"),
        report=report,
        tool_calls=final.get("tool_calls") or [],
        started_at=task.started_at or utcnow(),
        finished_at=utcnow(),
    )
    db.add(dr)
    persist(db)
    db.refresh(dr)

    return final.get("business_result_code"), {
        "diagnosis_run_id": dr.diagnosis_run_id,
        "correlation_run_id": correlation_run_id,
        "report_present": report is not None,
    }


@celery_app.task(name="diagnosis.run_analysis")
def run_diagnosis_analysis(task_id: str) -> dict:
    return execute_managed_task(task_id, _diagnosis_business)
