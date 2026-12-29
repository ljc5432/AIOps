"""Deterministic MySQL regression probes, only inside the native benchmark setup.

Uses new synthetic keys, never deletes records, and emits only aggregate evidence.
Invoked by native.py --verify-fixes before the workload worker starts.
"""
import argparse
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier

from sqlalchemy import event, select, text
from sqlalchemy.orm import Session

from .bench_app import settings
from aiops_platform.db.models import TaskEvent, TaskRun
from aiops_platform.db.models_detection import Detector, DetectorVersion
from aiops_platform.db.session import get_engine
from aiops_platform.modules.detection import registry
from aiops_platform.tasks import base


def concurrent_registration(engine, missing_model):
    key = "bench-reg-" + uuid.uuid4().hex
    if missing_model is DetectorVersion:
        with Session(engine) as db:
            db.add(Detector(detector_key=key, name="synthetic pre-existing detector"))
            db.commit()
    both_absent = Barrier(2, timeout=15)

    class RacingSession(Session):
        def scalar(self, statement, *args, **kwargs):
            value = super().scalar(statement, *args, **kwargs)
            if statement.column_descriptions[0].get("entity") is missing_model and value is None:
                both_absent.wait()
            return value

    def register(_):
        detector = registry.get("statistical_zscore")()
        detector.detector_key = key
        with RacingSession(engine, autoflush=False) as db:
            version_id = detector.get_or_create_version(db)
            db.commit()
            return version_id

    with ThreadPoolExecutor(max_workers=2) as workers:
        versions = list(workers.map(register, range(2)))
    with Session(engine) as db:
        detector_rows = db.query(Detector).filter_by(detector_key=key).count()
        version_rows = db.query(DetectorVersion).filter_by(detector_key=key).count()
    assert len(set(versions)) == detector_rows == version_rows == 1
    return {"case": "cold-detector" if missing_model is Detector else "cold-version",
            "callers_committed": 2, "distinct_version_ids": len(set(versions)),
            "detector_rows": detector_rows, "version_rows": version_rows}


def caller_transaction(engine):
    key, sentinel = "bench-rollback-" + uuid.uuid4().hex, "bench-pending-" + uuid.uuid4().hex
    detector = registry.get("statistical_zscore")()
    detector.detector_key = key
    with Session(engine, autoflush=False) as db:
        db.add(Detector(detector_key=sentinel, name="unrelated caller work"))
        detector.get_or_create_version(db)
        db.flush()
        assert db.query(Detector).filter(Detector.detector_key.in_([key, sentinel])).count() == 2
        with Session(engine) as observer:
            assert observer.query(Detector).filter(Detector.detector_key.in_([key, sentinel])).count() == 0
        db.rollback()
    with Session(engine) as db:
        assert db.query(Detector).filter(Detector.detector_key.in_([key, sentinel])).count() == 0
        assert db.query(DetectorVersion).filter_by(detector_key=key).count() == 0
    return {"caller_work_preserved_before_rollback": True, "registration_committed_early": False,
            "rows_after_rollback": 0}


def warm_registration(engine):
    detector = registry.get("statistical_zscore")()
    detector.detector_key = "bench-warm-" + uuid.uuid4().hex
    with Session(engine) as db:
        version_id = detector.get_or_create_version(db)
        record = db.scalar(select(Detector).filter_by(detector_key=detector.detector_key))
        record.is_active = False
        db.commit()
    writes = []

    def record_write(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("INSERT", "UPDATE", "DELETE")):
            writes.append(statement)

    event.listen(engine, "before_cursor_execute", record_write)
    try:
        with Session(engine) as db:
            assert detector.get_or_create_version(db) == version_id
            assert db.scalar(select(Detector).filter_by(detector_key=detector.detector_key)).is_active is False
            db.commit()
        assert not writes
    finally:
        event.remove(engine, "before_cursor_execute", record_write)
    return {"warm_path_write_statements": len(writes), "existing_metadata_preserved": True}


def failure_event(engine, message):
    task_id = "bench-failure-" + uuid.uuid4().hex
    with Session(engine) as db:
        db.add(TaskRun(task_id=task_id, task_type="SAMPLE", status="QUEUED"))
        db.commit()

    def fail(db, task):
        db.add(Detector(detector_key=task_id, name="uncommitted partial business data"))
        db.flush()
        raise ValueError(message)

    try:
        base.execute_managed_task(task_id, fail)
    except ValueError as exc:
        assert str(exc) == message
    else:
        raise AssertionError("original business exception was not propagated")
    with Session(engine) as db:
        task = db.get(TaskRun, task_id)
        events = db.scalars(select(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.id)).all()
        assert task.status == "FAILED" and task.finished_at is not None
        assert [item.to_status for item in events] == ["RUNNING", "FAILED"]
        assert len(events[-1].reason) <= 255 and len(task.error_summary) <= 8192
        assert db.query(Detector).filter_by(detector_key=task_id).count() == 0
        return {"input_characters": len(message), "status": task.status,
                "event_reason_characters": len(events[-1].reason),
                "error_summary_characters": len(task.error_summary),
                "error_summary_utf8_bytes": len(task.error_summary.encode("utf-8")),
                "partial_business_writes_rolled_back": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if (settings.database_url != "mysql+pymysql://bench:bench-only@127.0.0.1:13306/aiops_bench?charset=utf8mb4"
            or settings.celery_broker_url != "redis://127.0.0.1:16379/1"):
        raise RuntimeError("probes require the exact isolated native benchmark configuration")
    engine = get_engine()
    with engine.connect() as connection:
        mode = connection.scalar(text("SELECT @@session.sql_mode"))
        isolation = connection.scalar(text("SELECT @@session.transaction_isolation"))
    assert {"STRICT_TRANS_TABLES", "STRICT_ALL_TABLES"} & set(mode.split(","))
    assert isolation == "REPEATABLE-READ"
    result = {"schema_version": 1, "mysql_strict_mode": True, "isolation": isolation,
              "registration": [concurrent_registration(engine, model)
                               for _ in range(3) for model in (Detector, DetectorVersion)],
              "caller_transaction": caller_transaction(engine), "warm_path": warm_registration(engine),
              "failure_events": [failure_event(engine, message) for message in
                                 ("synthetic short error", "合成异常🔧" * 100, "合成异常🔧" * 10000)]}
    with args.output.open("x", encoding="utf-8") as output:
        output.write(json.dumps(result, ensure_ascii=False, indent=2) + "\n")
    print("MySQL registration, transaction and long-failure probes passed.")


if __name__ == "__main__":
    main()
