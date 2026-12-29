"""Regression coverage for the previously reproduced concurrency gaps.

SQLite + mocked publication, NOT Redis/MySQL capacity or actual crash-recovery tests.
"""
from datetime import timedelta
from unittest.mock import Mock

import pytest
from sqlalchemy import event

from aiops_platform.api.routers import tasks as router
from aiops_platform.core.time import utcnow
from aiops_platform.db.models import TaskRun
from aiops_platform.db.session import get_engine, get_session_factory
from aiops_platform.tasks import base


def test_same_http_idempotency_key_reuses_task(client, monkeypatch):
    publish = Mock()
    monkeypatch.setattr(router, "_enqueue", publish)
    responses = [client.post("/api/tasks", headers={"Idempotency-Key": "bench-same-request"},
                             json={"task_type": "SAMPLE", "input": {"synthetic": True}}) for _ in range(2)]
    assert all(response.status_code == 202 for response in responses)
    assert len({response.json()["task_id"] for response in responses}) == 1
    assert publish.call_count == 1


def test_interruption_after_acceptance_retains_outbox(monkeypatch):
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
        from aiops_platform.db.models import TaskOutbox
        assert db.get(TaskOutbox, task.task_id) is not None


def test_baseline_old_running_attempt_is_skipped_on_redelivery():
    with get_session_factory()() as db:
        db.add(TaskRun(task_id="bench-abandoned", task_type="SAMPLE", status="RUNNING",
                       started_at=utcnow() - timedelta(hours=1), attempt_count=1))
        db.commit()
    business = Mock(return_value=("SAMPLE_DONE", {}))
    result = base.execute_managed_task("bench-abandoned", business)
    assert result["status"] == "RUNNING"
    business.assert_not_called()


def test_pending_same_name_uploads_reference_distinct_immutable_files(client, monkeypatch, tmp_path):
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
    assert paths[0] != paths[1]
    assert [Path(path).read_bytes() for path in paths] == contents


def test_task_list_event_loading_is_bounded(client, monkeypatch):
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
    assert counts == [3, 3]  # count + task rows + one batched event query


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
