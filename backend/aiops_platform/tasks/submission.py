"""Atomic submission, owner-scoped idempotency and bounded unfinished work."""
from dataclasses import dataclass
import hashlib
import json
import re
from collections.abc import Callable

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..api.deps import CurrentUser, get_current_user
from ..config import get_settings
from ..core.enums import ErrorCategory
from ..core.errors import PlatformError
from ..core.ids import new_id
from ..db.models import AdmissionCounter, Submission, TaskRun


@dataclass(frozen=True)
class SubmissionContext:
    owner: str = "anonymous"
    scope: str = "internal"
    key: str | None = None


def submission_context(request: Request, user: CurrentUser = Depends(get_current_user)) -> SubmissionContext:
    key = request.headers.get("Idempotency-Key")
    if key is not None and not re.fullmatch(r"[\x21-\x7e]{1,128}", key):
        raise PlatformError("INVALID_IDEMPOTENCY_KEY", "幂等键须为 1–128 个可见 ASCII 字符", http_status=400)
    return SubmissionContext(user.username, request.url.path, key)


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":"),
                                     ensure_ascii=False, default=str).encode()).hexdigest()


def counter_scopes(owner: str, task_type: str) -> tuple[str, ...]:
    return ("global", "owner:" + digest(owner), "type:" + task_type)


def lock_counter(db: Session, scope: str) -> AdmissionCounter:
    table = AdmissionCounter.__table__
    dialect = db.bind.dialect.name
    if dialect == "mysql":
        from sqlalchemy.dialects.mysql import insert
        statement = insert(table).values(scope=scope, active=0)
        statement = statement.on_duplicate_key_update(scope=table.c.scope)
    elif dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
        statement = insert(table).values(scope=scope, active=0).on_conflict_do_nothing()
    else:
        raise NotImplementedError("Task admission supports MySQL and SQLite")
    db.execute(statement)
    return db.scalar(select(AdmissionCounter).where(AdmissionCounter.scope == scope)
                     .with_for_update().execution_options(populate_existing=True))


def reserve(db: Session, task_type: str, owner: str) -> None:
    settings = get_settings()
    limits = (settings.task_backlog_global, settings.task_backlog_per_user, settings.task_backlog_per_type)
    counters = [lock_counter(db, scope) for scope in counter_scopes(owner, task_type)]
    for counter, limit in zip(counters, limits):
        if counter.active >= max(1, limit):
            raise PlatformError("TASK_BACKLOG_FULL", "任务较多，请稍后重试", category=ErrorCategory.DEPENDENCY_ERROR,
                                retryable=True, http_status=429,
                                headers={"Retry-After": str(settings.task_retry_after_seconds)})
    for counter in counters:
        counter.active += 1
    db.flush()


def release(db: Session, task: TaskRun) -> None:
    if not task.admission_reserved:
        return
    for scope in counter_scopes(task.owner_username or "anonymous", task.task_type):
        counter = lock_counter(db, scope)
        if counter.active <= 0:
            raise RuntimeError("Admission counter is inconsistent; refusing a silent underflow")
        counter.active -= 1
    task.admission_reserved = False


def submit(db: Session, context: SubmissionContext | None, payload,
           create: Callable[[], tuple[TaskRun | None, str | None]]) -> tuple[TaskRun | None, str | None, bool]:
    """Resource, quota, task, outbox and idempotency record commit or roll back together.

    The short global admission lock also serializes duplicate cold submissions. No
    broker calls, file copying or business execution are allowed inside this lock.
    """
    context = context or SubmissionContext()
    key = context.key or new_id("request")
    request_id = digest([context.owner, context.scope, key])
    payload_hash = digest(payload)
    try:
        lock_counter(db, "global")
        existing = db.scalar(select(Submission).where(Submission.submission_id == request_id).with_for_update())
        if existing is not None:
            if existing.payload_hash != payload_hash:
                raise PlatformError("IDEMPOTENCY_CONFLICT", "同一幂等键对应了不同请求内容", http_status=409)
            task_id, resource_id = existing.task_id, existing.resource_id
            db.commit()
            return (db.get(TaskRun, task_id) if task_id else None), resource_id, False
        task, resource_id = create()
        db.add(Submission(submission_id=request_id, payload_hash=payload_hash,
                          task_id=task.task_id if task else None, resource_id=resource_id))
        db.commit()
        if task is not None:
            db.refresh(task)
        return task, resource_id, True
    except BaseException:
        db.rollback()
        raise
