"""Characterize pre-optimization gaps; change these expectations when each gap is fixed.

SQLite + mocked publication, NOT Redis/MySQL capacity or actual crash-recovery tests.
"""
from datetime import timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aiops_platform.api.routers import tasks as router
from aiops_platform.core.time import utcnow
from aiops_platform.db.models import TaskRun
from aiops_platform.db.session import get_engine, get_session_factory
from aiops_platform.tasks import base


def test_baseline_same_http_idempotency_key_creates_two_tasks(client, monkeypatch):
    publish = Mock()
    monkeypatch.setattr(router, "_enqueue", publish)
    responses = [client.post("/api/tasks", headers={"Idempotency-Key": "bench-same-request"},
                             json={"task_type": "SAMPLE", "input": {"synthetic": True}}) for _ in range(2)]
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["task_id"] for response in responses}) == 2
    assert publish.call_count == 2


def test_baseline_interruption_between_queued_commit_and_publish_leaves_queued(monkeypatch):
    class SimulatedProcessExit(BaseException):
        pass

    publish = Mock(side_effect=SimulatedProcessExit)
    monkeypatch.setattr(router, "_enqueue", publish)
    with get_session_factory()() as db:
        with pytest.raises(SimulatedProcessExit):
            router.dispatch_task(db, "SAMPLE", {"synthetic": True})
    # Reopen the session: the QUEUED state was really committed, not just cached.
    with get_session_factory()() as db:
        task = db.query(TaskRun).one()
        assert task.status == "QUEUED" and task.started_at is None
        assert [event.to_status for event in task.events] == ["PENDING", "QUEUED"]


def test_baseline_old_running_attempt_is_skipped_on_redelivery():
    with get_session_factory()() as db:
        db.add(TaskRun(task_id="bench-abandoned", task_type="SAMPLE", status="RUNNING",
                       started_at=utcnow() - timedelta(hours=1), attempt_count=1))
        db.commit()
    business = Mock(return_value=("SAMPLE_DONE", {}))
    result = base.execute_managed_task("bench-abandoned", business)
    assert result["status"] == "RUNNING"
    business.assert_not_called()


def test_baseline_concurrent_first_detector_registration_hits_unique_constraint(tmp_path):
    from aiops_platform.db.models_detection import Detector, DetectorVersion
    from aiops_platform.modules.detection import registry

    both_absent = Barrier(2, timeout=10)

    class RegisterSession(Session):
        def scalar(self, statement, *args, **kwargs):
            value = super().scalar(statement, *args, **kwargs)
            if statement.column_descriptions[0].get("entity") is Detector and value is None:
                both_absent.wait()
            return value

    engine = create_engine(f"sqlite:///{tmp_path / 'registration.sqlite'}")
    Detector.__table__.create(engine)
    DetectorVersion.__table__.create(engine)
    try:
        def register(_):
            with RegisterSession(engine) as db:
                try:
                    result = registry.get("statistical_zscore")().get_or_create_version(db)
                    db.commit()
                    return result
                except IntegrityError:
                    db.rollback()
                    return "unique-conflict"

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(register, range(2)))
        assert results.count("unique-conflict") == 1
        with Session(engine) as db:
            assert db.query(Detector).count() == db.query(DetectorVersion).count() == 1
    finally:
        engine.dispose()


def test_baseline_long_error_event_exceeds_declared_mysql_column_length():
    from aiops_platform.db.models import TaskEvent

    with get_session_factory()() as db:
        db.add(TaskRun(task_id="bench-long-error", task_type="SAMPLE", status="QUEUED"))
        db.commit()

    def fail(db, task):
        raise ValueError("synthetic error " * 40)

    with pytest.raises(ValueError):
        base.execute_managed_task("bench-long-error", fail)
    with get_session_factory()() as db:
        failure = db.query(TaskEvent).filter_by(task_id="bench-long-error", to_status="FAILED").one()
        # SQLite does not enforce VARCHAR length. MySQL strict mode rejects this event
        # and rolls back FAILED, as observed in the real MySQL cold-detection run.
        assert len(failure.reason) > TaskEvent.__table__.c.reason.type.length == 255


def test_baseline_pending_uploads_with_same_name_reference_overwritten_file(client, monkeypatch, tmp_path):
    from pathlib import Path
    from aiops_platform.api.routers import datasets

    monkeypatch.setattr(datasets, "_resolve_data_dir", lambda: tmp_path)
    monkeypatch.setattr(router, "_enqueue", Mock())
    contents = [b"timestamp,service_id,metric_name,metric_value\n2026-01-01T00:00:00Z,bench,a,1\n",
                b"timestamp,service_id,metric_name,metric_value\n2026-01-01T00:00:00Z,bench,a,2\n"]
    bodies = [client.post("/api/datasets/upload", data={"dataset_name": "bench-same-name"},
                          files={"file": ("metrics.csv", content, "text/csv")}).json() for content in contents]
    assert bodies[0]["dataset"]["dataset_version_id"] != bodies[1]["dataset"]["dataset_version_id"]
    paths = [body["task"]["input_refs"]["file_path"] for body in bodies]
    assert paths[0] == paths[1] and Path(paths[0]).read_bytes() == contents[1]


def test_baseline_task_list_event_loading_adds_one_select_per_task(client, monkeypatch):
    monkeypatch.setattr(router, "_enqueue", Mock())
    counts = []
    statements = []

    def count_select(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    for size in (1, 4):
        while True:
            with get_session_factory()() as db:
                current = db.query(TaskRun).count()
            if current >= size:
                break
            assert client.post("/api/tasks", json={"task_type": "SAMPLE"}).status_code == 202
        event.listen(get_engine(), "before_cursor_execute", count_select)
        try:
            statements.clear()
            response = client.get("/api/tasks", params={"limit": 20})
            assert response.status_code == 200 and len(response.json()["items"]) == size
            counts.append(len(statements))
        finally:
            event.remove(get_engine(), "before_cursor_execute", count_select)
    assert counts == [3, 6]  # count + task rows + N lazy-loaded event lists


def test_generated_metrics_ingest_and_detection(client, tmp_path):
    from scripts.concurrency.generate import generate

    manifest = generate(tmp_path, ["smoke"])
    entry = manifest["datasets"]["smoke"]
    with (tmp_path / entry["file"]).open("rb") as data:
        response = client.post("/api/datasets/upload", files={"file": (entry["file"], data, "text/csv")},
                               data={"dataset_name": "bench-generated-smoke"})
    assert response.status_code == 202
    body = response.json()
    assert body["task"]["status"] == "SUCCEEDED"
    assert body["task"]["output_refs"]["metrics"] == entry["rows"] == 180
    dataset_id = body["dataset"]["dataset_version_id"]
    assert client.get(f"/api/datasets/{dataset_id}/metrics").json()["total"] == 180
    detection = client.post("/api/detection/runs", json={"dataset_version_id": dataset_id,
                             "detector_key": "statistical_zscore", "config": {}})
    assert detection.status_code == 202
    assert detection.json()["status"] == "SUCCEEDED"
