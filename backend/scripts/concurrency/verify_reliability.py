"""Independent MySQL connection probes, only inside the dedicated benchmark stack."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
from threading import Barrier
from uuid import uuid4

from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import sessionmaker

from .bench_app import settings
from aiops_platform.api.routers.tasks import dispatch_task
from aiops_platform.core.enums import TaskStatus
from aiops_platform.core.errors import PlatformError
from aiops_platform.core.time import utcnow
from aiops_platform.db.models import AdmissionCounter, TaskRun
from aiops_platform.db.models_detection import DetectionRun
from aiops_platform.tasks import base, maintenance
from aiops_platform.tasks.submission import SubmissionContext, counter_scopes


def main():
    if not settings.database_url.startswith("mysql") or settings.app_env != "bench":
        raise RuntimeError("Requires isolated MySQL benchmark environment")
    engine = create_engine(settings.database_url, pool_size=16, max_overflow=0, pool_pre_ping=True)
    factory, prefix = sessionmaker(bind=engine), "probe-" + uuid4().hex[:12]
    result = {}
    try:
        # Start simultaneous submissions with independent DB connections.
        barrier = Barrier(12, timeout=20)

        def duplicate(_):
            barrier.wait()
            with factory() as db:
                return dispatch_task(db, "SAMPLE", {"synthetic": True},
                                     context=SubmissionContext(prefix, "/probe/duplicate", "same")).task_id

        with ThreadPoolExecutor(max_workers=12) as pool:
            task_ids = list(pool.map(duplicate, range(12)))
        assert len(set(task_ids)) == 1
        result["mysql_concurrent_duplicate_requests"] = {"requests": 12, "unique_tasks": 1}

        prior = settings.task_backlog_per_user
        settings.task_backlog_per_user = 3
        barrier = Barrier(12, timeout=20)

        def bounded(index):
            barrier.wait()
            try:
                with factory() as db:
                    dispatch_task(db, "SAMPLE", {"synthetic": True},
                                  context=SubmissionContext(prefix + "-limit", "/probe/admission", str(index)))
                return 202
            except PlatformError as error:
                assert error.http_status == 429
                return 429

        try:
            with ThreadPoolExecutor(max_workers=12) as pool:
                statuses = list(pool.map(bounded, range(12)))
        finally:
            settings.task_backlog_per_user = prior
        assert statuses.count(202) == 3 and statuses.count(429) == 9
        result["mysql_atomic_admission"] = {"simultaneous_requests": 12, "limit": 3, "accepted": 3, "rejected": 9}

        # No outbox for this special probe: only these two local attempts may execute it.
        task_id = prefix + "-fencing"
        with factory() as db:
            db.add(TaskRun(task_id=task_id, task_type="SAMPLE", status="QUEUED"))
            db.commit()
        old_factory = base.get_session_factory
        base.get_session_factory = lambda: factory
        try:
            with factory() as stale:
                task = stale.get(TaskRun, task_id)
                assert base._claim_task(stale, task)
                token = task.lease_token
                stale.add(DetectionRun(task_id=task_id))
                stale.flush()  # Real uncommitted old business output, not just an old final status.
                with factory() as other:
                    other.execute(update(TaskRun).where(TaskRun.task_id == task_id)
                                  .values(lease_expires_at=utcnow() - timedelta(seconds=1)))
                    other.commit()
                maintenance.recover_expired()

                def winner(db, current):
                    db.add(DetectionRun(task_id=current.task_id))
                    db.flush()
                    return "WINNER", {"attempt": 2}

                assert base.execute_managed_task(task_id, winner)["status"] == "SUCCEEDED"
                try:
                    base.finish_attempt(stale, task, token, TaskStatus.SUCCEEDED, output_refs={"stale": True})
                    raise AssertionError("Stale owner committed")
                except base.LeaseLost:
                    stale.rollback()
            with factory() as db:
                assert db.query(DetectionRun).filter_by(task_id=task_id).count() == 1
                assert db.get(TaskRun, task_id).output_refs == {"attempt": 2}
            result["mysql_stale_business_fencing"] = {"committed_outputs": 1, "winning_attempt": 2, "stale_commit_rejected": True}
        finally:
            base.get_session_factory = old_factory
        with factory() as db:
            result["isolation_level"] = db.connection().get_isolation_level()
    finally:
        engine.dispose()
    print("RELIABILITY_RESULT=" + json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
