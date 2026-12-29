"""Independent DB-backed outbox/recovery process; works while Redis is unavailable.

Run ``python -m aiops_platform.tasks.maintenance`` alongside API and workers.
Multiple instances are safe: short publication leases and conditional recovery
updates coordinate them without relying on a broker-based scheduler.
"""
import argparse
from datetime import timedelta
import logging
import signal
from threading import Event

from sqlalchemy import or_, select, update

from ..config import get_settings
from ..core.enums import TaskStatus
from ..core.ids import new_id
from ..core.logging import setup_logging
from ..core.time import utcnow
from ..db.models import TaskEvent, TaskOutbox, TaskRun
from ..db.session import get_session_factory
from .base import transition
from .submission import release

logger = logging.getLogger(__name__)


def publish_one(task_id: str) -> bool:
    from ..api.routers.tasks import TASK_DISPATCH

    now, token = utcnow(), new_id("publish")
    settings = get_settings()
    with get_session_factory()() as db:
        task_type = db.scalar(select(TaskRun.task_type).where(TaskRun.task_id == task_id, TaskRun.status == "QUEUED"))
        if task_type is None:
            return False
        claimed = db.execute(update(TaskOutbox).where(
            TaskOutbox.task_id == task_id, TaskOutbox.available_at <= now,
            or_(TaskOutbox.claim_expires_at.is_(None), TaskOutbox.claim_expires_at <= now),
        ).values(claim_token=token, claim_expires_at=now + timedelta(seconds=max(10, settings.task_publish_timeout_seconds * 3))))
        db.commit()
        if claimed.rowcount != 1:
            return False
    error = None
    try:
        TASK_DISPATCH[task_type].apply_async(args=[task_id], retry=False, task_id=new_id("delivery"))
    except Exception as exc:
        # Record the exception type, never broker URLs/credentials or response text.
        error = type(exc).__name__
    with get_session_factory()() as db:
        values = dict(claim_token=None, claim_expires_at=None, last_error=error,
                      available_at=utcnow() + timedelta(seconds=(settings.task_retry_after_seconds if error
                                                               else settings.task_republish_seconds)))
        if error is None:
            values.update(published_at=utcnow(), publish_count=TaskOutbox.publish_count + 1)
        db.execute(update(TaskOutbox).where(TaskOutbox.task_id == task_id, TaskOutbox.claim_token == token).values(**values))
        db.commit()
    return error is None


def recover_expired(limit: int = 100) -> int:
    settings, now = get_settings(), utcnow()
    runtime_cutoff = now - timedelta(seconds=settings.task_max_runtime_seconds)
    with get_session_factory()() as db:
        candidates = db.scalars(select(TaskRun.task_id).where(
            TaskRun.status == "RUNNING", TaskRun.lease_token.is_not(None),
            or_(TaskRun.lease_expires_at <= now, TaskRun.attempt_started_at <= runtime_cutoff),
        ).limit(limit)).all()
    recovered = 0
    for task_id in candidates:
        with get_session_factory()() as db:
            # Current read is essential under MySQL REPEATABLE READ.
            task = db.scalar(select(TaskRun).where(TaskRun.task_id == task_id).with_for_update())
            current = utcnow().replace(tzinfo=None)
            if task is None or task.status != "RUNNING" or task.lease_token is None:
                continue
            timed_out = task.attempt_started_at.replace(tzinfo=None) <= runtime_cutoff.replace(tzinfo=None)
            if task.lease_expires_at.replace(tzinfo=None) > current and not timed_out:
                continue
            task.lease_token = task.lease_expires_at = None
            if timed_out or task.attempt_count >= settings.task_max_attempts:
                transition(db, task, TaskStatus.TIMED_OUT if timed_out else TaskStatus.FAILED, commit=False,
                           reason="任务执行超时" if timed_out else "中断恢复次数已达上限",
                           error_summary="Execution deadline exceeded" if timed_out else "Worker lease expired; retry budget exhausted")
                release(db, task)
            else:
                transition(db, task, TaskStatus.QUEUED, reason="执行租约过期，等待重新投递", commit=False)
                db.execute(update(TaskOutbox).where(TaskOutbox.task_id == task_id)
                           .values(available_at=utcnow(), claim_token=None, claim_expires_at=None))
            db.commit()
            recovered += 1
    return recovered


def tick(limit: int = 100) -> dict:
    recovered = recover_expired(limit)
    with get_session_factory()() as db:
        candidates = db.scalars(select(TaskOutbox.task_id).join(TaskRun).where(
            TaskRun.status == "QUEUED", TaskOutbox.available_at <= utcnow(),
            or_(TaskOutbox.claim_expires_at.is_(None), TaskOutbox.claim_expires_at <= utcnow()),
        ).order_by(TaskOutbox.available_at).limit(limit)).all()
    return {"recovered": recovered, "published": sum(publish_one(task_id) for task_id in candidates)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--interval", type=float, default=1)
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()
    setup_logging()
    stop = Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stop.set())
    while not stop.is_set():
        try:
            result = tick()
            if any(result.values()):
                logger.info("Task maintenance: %s", result)
        except Exception as exc:
            logger.warning("Task maintenance temporarily unavailable (%s)", type(exc).__name__)
        if args.once:
            return
        stop.wait(max(.1, args.interval))


if __name__ == "__main__":
    main()
