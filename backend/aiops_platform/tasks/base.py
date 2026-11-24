"""任务生命周期管理：状态流转、事件记录、错误捕获，见 0.4 §3/§4/§6。"""
import logging
import time
from collections.abc import Callable

from sqlalchemy.orm import Session

from ..core.enums import ErrorCategory, TaskStatus
from ..core.errors import PlatformError
from ..core.logging import task_id_var
from ..core.metrics import record_task_run
from ..core.time import utcnow
from ..db.models import TaskEvent, TaskRun
from ..db.session import get_session_factory

logger = logging.getLogger(__name__)


def transition(
    db: Session,
    task: TaskRun,
    to_status: TaskStatus,
    *,
    reason: str | None = None,
    business_result_code: str | None = None,
    output_refs: dict | None = None,
    error_summary: str | None = None,
    commit: bool = True,
) -> TaskRun:
    """将任务流转到新状态并记录状态事件。"""
    from_status = task.status
    task.status = to_status.value
    now = utcnow()
    if to_status == TaskStatus.QUEUED and not task.queued_at:
        task.queued_at = now
    if to_status == TaskStatus.RUNNING and not task.started_at:
        task.started_at = now
        task.attempt_count = (task.attempt_count or 0) + 1
    if to_status in TaskStatus.terminal():
        task.finished_at = now
    if business_result_code is not None:
        task.business_result_code = business_result_code
    if output_refs is not None:
        task.output_refs = output_refs
    if error_summary is not None:
        task.error_summary = error_summary
    task.updated_at = now
    db.add(
        TaskEvent(
            task_id=task.task_id,
            from_status=from_status,
            to_status=to_status.value,
            reason=reason,
        )
    )
    if commit:
        db.commit()
        db.refresh(task)
    return task


# 业务函数签名：(db, task) -> (business_result_code, output_refs)
BusinessFn = Callable[[Session, TaskRun], tuple[str | None, dict | None]]


def execute_managed_task(task_id: str, business_fn: BusinessFn) -> dict:
    """在独立 DB 会话中执行任务：RUNNING → SUCCEEDED/FAILED，记录事件与错误。"""
    db = get_session_factory()()
    task = db.get(TaskRun, task_id)
    if task is None:
        db.close()
        raise PlatformError(
            "TASK_NOT_FOUND",
            f"任务不存在: {task_id}",
            category=ErrorCategory.VALIDATION_ERROR,
        )
    try:
        ctx_token = task_id_var.set(task_id)
        started = time.perf_counter()
        if task.status in (TaskStatus.PENDING.value, TaskStatus.QUEUED.value):
            transition(db, task, TaskStatus.RUNNING, reason="worker 开始执行")
        result_code, output = business_fn(db, task)
        transition(
            db,
            task,
            TaskStatus.SUCCEEDED,
            reason="执行完成",
            business_result_code=result_code,
            output_refs=output,
        )
        record_task_run(task.task_type, task.status.lower(), time.perf_counter() - started)
        return {
            "task_id": task_id,
            "status": task.status,
            "business_result_code": task.business_result_code,
        }
    except PlatformError as e:
        logger.warning("任务 %s 平台错误: %s", task_id, e.error_code)
        transition(
            db,
            task,
            TaskStatus.FAILED,
            reason=f"{e.error_code}: {e.message}",
            error_summary=f"{e.error_code}: {e.message}",
        )
        record_task_run(task.task_type, task.status.lower(), time.perf_counter() - started)
        raise
    except Exception as e:  # noqa: BLE001
        logger.exception("任务 %s 未预期错误", task_id)
        transition(
            db,
            task,
            TaskStatus.FAILED,
            reason=f"{type(e).__name__}: {e}",
            error_summary=f"{type(e).__name__}: {e}",
        )
        record_task_run(task.task_type, task.status.lower(), time.perf_counter() - started)
        raise
    finally:
        task_id_var.reset(ctx_token)
        db.close()
