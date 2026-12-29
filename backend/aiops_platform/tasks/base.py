"""任务生命周期管理：状态流转、事件记录、错误捕获，见 0.4 §3/§4/§6。"""
import logging
import time
from datetime import timedelta
from threading import Event, Thread
from collections.abc import Callable

from sqlalchemy import event, update
from sqlalchemy.orm import Session

from ..core.enums import ErrorCategory, TaskStatus
from ..config import get_settings
from ..core.ids import new_id
from ..core.errors import PlatformError
from ..core.logging import task_id_var
from ..core.metrics import record_task_run
from ..core.time import utcnow
from ..db.models import TaskEvent, TaskRun
from ..db.session import get_session_factory
from .submission import release

logger = logging.getLogger(__name__)
EVENT_REASON_MAX_LENGTH = TaskEvent.__table__.c.reason.type.length
# MySQL TEXT is limited by bytes. 8192 Unicode characters fit even under utf8mb4.
ERROR_SUMMARY_MAX_LENGTH = 8192


def _bounded_text(value: str | None, limit: int) -> str | None:
    if value is None or len(value) <= limit:
        return value
    return value[:limit - 3] + "..."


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
    if to_status == TaskStatus.RUNNING:
        task.started_at = task.started_at or now
        task.attempt_count = (task.attempt_count or 0) + 1
    if to_status in TaskStatus.terminal():
        task.finished_at = now
    if business_result_code is not None:
        task.business_result_code = business_result_code
    if output_refs is not None:
        task.output_refs = output_refs
    if error_summary is not None:
        task.error_summary = _bounded_text(error_summary, ERROR_SUMMARY_MAX_LENGTH)
    task.updated_at = now
    db.add(
        TaskEvent(
            task_id=task.task_id,
            attempt=task.attempt_count or 1,
            from_status=from_status,
            to_status=to_status.value,
            reason=_bounded_text(reason, EVENT_REASON_MAX_LENGTH),
        )
    )
    if commit:
        db.commit()
        db.refresh(task)
    return task


# 业务函数签名：(db, task) -> (business_result_code, output_refs)
BusinessFn = Callable[[Session, TaskRun], tuple[str | None, dict | None]]


def _claim_task(db: Session, task: TaskRun) -> bool:
    """仅允许一个 worker 领取当前尝试。等待重试的任务必须先由调度方重新入队。"""
    if task.status not in (TaskStatus.PENDING.value, TaskStatus.QUEUED.value):
        return False

    # 两个 worker 可能读到同一份旧状态。由数据库裁决，领取和开始事件在同一事务提交。
    # 保留 ORM 对象的旧状态，供 transition 记录真实的 from_status。
    now, token = utcnow(), new_id("lease")
    expires = now + timedelta(seconds=get_settings().task_lease_seconds)
    claimed = db.execute(
        update(TaskRun)
        .where(
            TaskRun.task_id == task.task_id,
            TaskRun.status == task.status,
            TaskRun.attempt_count == task.attempt_count,
        )
        .values(status=TaskStatus.RUNNING.value, lease_token=token, lease_expires_at=expires,
                attempt_started_at=now)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:
        # 结束旧事务，重新查询才能在可重复读隔离级别下看到获胜者提交的状态。
        db.rollback()
        return False
    task.lease_token, task.lease_expires_at, task.attempt_started_at = token, expires, now
    transition(db, task, TaskStatus.RUNNING, reason="worker 开始执行")
    return True


def _task_result(task: TaskRun) -> dict:
    return {
        "task_id": task.task_id,
        "status": task.status,
        "business_result_code": task.business_result_code,
    }


class LeaseLost(Exception):
    """A newer attempt owns the task; all uncommitted business writes must roll back."""


def renew_lease(task_id: str, token: str) -> bool:
    now = utcnow()
    with get_session_factory()() as db:
        result = db.execute(update(TaskRun).where(
            TaskRun.task_id == task_id, TaskRun.status == "RUNNING", TaskRun.lease_token == token,
            TaskRun.lease_expires_at > now,
        ).values(lease_expires_at=now + timedelta(seconds=get_settings().task_lease_seconds)))
        db.commit()
        return result.rowcount == 1


def _heartbeat(task_id: str, token: str, stop: Event):
    interval = max(.2, min(get_settings().task_heartbeat_seconds, get_settings().task_lease_seconds / 3))
    while not stop.wait(interval):
        try:
            if not renew_lease(task_id, token):
                return
        except Exception:
            logger.warning("Task heartbeat unavailable; fenced commit will verify ownership")


def _reject_business_commit(db):
    if db.info.get("managed_task"):
        raise RuntimeError("Task business code must use persist(db); only the fenced terminal commit is allowed")


def finish_attempt(db: Session, task: TaskRun, token: str, status: TaskStatus, **kwargs):
    """The ownership CAS, business writes, terminal state and quota release are atomic."""
    db.flush()
    now = utcnow()
    result = db.execute(update(TaskRun).where(
        TaskRun.task_id == task.task_id, TaskRun.status == "RUNNING",
        TaskRun.lease_token == token, TaskRun.lease_expires_at > now,
        TaskRun.attempt_started_at > now - timedelta(seconds=get_settings().task_max_runtime_seconds),
    ).values(lease_token=None, lease_expires_at=None).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise LeaseLost()
    task.lease_token = task.lease_expires_at = None
    transition(db, task, status, commit=False, **kwargs)
    release(db, task)
    db.info.pop("managed_task", None)
    db.commit()
    db.refresh(task)


def execute_managed_task(task_id: str, business_fn: BusinessFn) -> dict:
    """At-least-once deliveries; fenced, atomic database side effects for each task."""
    with get_session_factory()() as db:
        task = db.get(TaskRun, task_id)
        if task is None:
            raise PlatformError(
                "TASK_NOT_FOUND",
                f"任务不存在: {task_id}",
                category=ErrorCategory.VALIDATION_ERROR,
            )
        if not _claim_task(db, task):
            db.refresh(task)
            return _task_result(task)

        token = task.lease_token
        stop = Event()
        heartbeat = None
        # SQLite's in-memory functional tests share one connection; no background writer there.
        if db.bind.dialect.name != "sqlite":
            heartbeat = Thread(target=_heartbeat, args=(task_id, token, stop), daemon=True)
            heartbeat.start()
        db.info["managed_task"] = True
        event.listen(db, "before_commit", _reject_business_commit)
        ctx_token = task_id_var.set(task_id)
        started = time.perf_counter()
        try:
            result_code, output = business_fn(db, task)
            finish_attempt(
                db,
                task,
                token,
                TaskStatus.SUCCEEDED,
                reason="执行完成",
                business_result_code=result_code,
                output_refs=output,
            )
        except LeaseLost:
            db.rollback()
            db.refresh(task)
            return _task_result(task)
        except Exception as exc:
            # 先撤销尚未提交的业务写入，避免记录 FAILED 时把半成品一并提交。
            db.rollback()
            if isinstance(exc, PlatformError):
                logger.warning("任务 %s 平台错误: %s", task_id, exc.error_code)
                summary = f"{exc.error_code}: {exc.message}"
            else:
                logger.exception("任务 %s 未预期错误", task_id)
                summary = f"{type(exc).__name__}: {exc}"
            try:
                finish_attempt(db, task, token, TaskStatus.FAILED, reason=summary, error_summary=summary)
            except LeaseLost:
                db.rollback()
                db.refresh(task)
                return _task_result(task)
            record_task_run(task.task_type, task.status.lower(), time.perf_counter() - started)
            raise
        finally:
            stop.set()
            if heartbeat is not None:
                heartbeat.join(timeout=1)
            db.info.pop("managed_task", None)
            task_id_var.reset(ctx_token)
        record_task_run(task.task_type, task.status.lower(), time.perf_counter() - started)
        return _task_result(task)
