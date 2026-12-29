"""Fault-boundary and lifecycle assertions; distributed probes live in scripts/concurrency."""
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine, select, update
from sqlalchemy.orm import Session, sessionmaker

from aiops_platform.api.routers import tasks as router
from aiops_platform.config import get_settings
from aiops_platform.core.time import utcnow
from aiops_platform.db.base import Base
from aiops_platform.db.models import AdmissionCounter, Submission, TaskOutbox, TaskRun
from aiops_platform.db.models_data import DatasetVersion
from aiops_platform.db.models_detection import DetectionRun
from aiops_platform.db.session import get_session_factory
from aiops_platform.tasks import base, maintenance
from aiops_platform.tasks.celery_app import celery_app


@pytest.fixture
def async_accept():
    previous = celery_app.conf.task_always_eager
    celery_app.conf.update(task_always_eager=False)
    try:
        yield
    finally:
        celery_app.conf.update(task_always_eager=previous)


def accepted(client, key="one", value=1):
    return client.post("/api/tasks", headers={"Idempotency-Key": key},
                       json={"task_type": "SAMPLE", "input": {"value": value}})


def assert_no_reservations():
    with get_session_factory()() as db:
        assert all(counter.active == 0 for counter in db.scalars(select(AdmissionCounter)))


def test_conflicting_key_does_not_create_second_task(client, async_accept):
    assert accepted(client).status_code == 202
    assert accepted(client, value=2).status_code == 409
    with get_session_factory()() as db:
        assert db.query(TaskRun).count() == db.query(Submission).count() == db.query(TaskOutbox).count() == 1


def test_idempotency_scope_uses_authenticated_owner(client, async_accept):
    from aiops_platform.api.deps import CurrentUser, get_current_user
    from aiops_platform.main import app
    try:
        app.dependency_overrides[get_current_user] = lambda: CurrentUser("owner-a", "admin")
        first = accepted(client).json()
        app.dependency_overrides[get_current_user] = lambda: CurrentUser("owner-b", "admin")
        second = accepted(client).json()
        assert first["task_id"] != second["task_id"]
    finally:
        app.dependency_overrides.pop(get_current_user, None)


def test_full_backlog_rejects_without_task_or_dataset_or_file(client, async_accept, monkeypatch, tmp_path):
    from aiops_platform.api.routers import datasets
    monkeypatch.setattr(get_settings(), "task_backlog_global", 1)
    monkeypatch.setattr(datasets, "_resolve_data_dir", lambda: tmp_path)
    assert accepted(client).status_code == 202
    # Retries remain valid even when the backlog is full.
    assert accepted(client).status_code == 202
    rejected = accepted(client, key="two")
    assert rejected.status_code == 429 and int(rejected.headers["Retry-After"]) > 0
    upload = client.post("/api/datasets/upload", files={"file": ("same.csv", b"a,b\n1,2\n")})
    assert upload.status_code == 429
    assert list(tmp_path.iterdir()) == []
    with get_session_factory()() as db:
        assert db.query(TaskRun).count() == 1 and db.query(DatasetVersion).count() == 0


def test_broker_outage_keeps_accepted_task_and_retries_publication(client, async_accept, monkeypatch):
    task_id = accepted(client).json()["task_id"]
    producer = Mock(side_effect=ConnectionError("must not persist connection details"))
    monkeypatch.setattr(router.TASK_DISPATCH["SAMPLE"], "apply_async", producer)
    assert maintenance.publish_one(task_id) is False
    with get_session_factory()() as db:
        box = db.get(TaskOutbox, task_id)
        assert box.last_error == "ConnectionError" and box.publish_count == 0
        assert db.get(TaskRun, task_id).status == "QUEUED"
        box.available_at = utcnow() - timedelta(seconds=1)
        db.commit()
    producer.side_effect = None
    assert maintenance.publish_one(task_id) is True
    business = Mock(return_value=("DONE", {}))
    assert base.execute_managed_task(task_id, business)["status"] == "SUCCEEDED"
    assert base.execute_managed_task(task_id, business)["status"] == "SUCCEEDED"
    business.assert_called_once()
    assert_no_reservations()


def test_expired_attempt_is_requeued_then_finishes_once(client, async_accept):
    task_id = accepted(client).json()["task_id"]
    with get_session_factory()() as db:
        task = db.get(TaskRun, task_id)
        assert base._claim_task(db, task)
        task.lease_expires_at = utcnow() - timedelta(seconds=1)
        db.commit()
    assert maintenance.recover_expired() == 1
    assert maintenance.recover_expired() == 0
    business = Mock(return_value=("RECOVERED", {}))
    assert base.execute_managed_task(task_id, business)["status"] == "SUCCEEDED"
    with get_session_factory()() as db:
        assert db.get(TaskRun, task_id).attempt_count == 2
    assert_no_reservations()


@pytest.mark.parametrize("timed_out", [False, True])
def test_retry_budget_and_runtime_deadline_release_admission(client, async_accept, timed_out):
    task_id = accepted(client).json()["task_id"]
    with get_session_factory()() as db:
        task = db.get(TaskRun, task_id)
        base._claim_task(db, task)
        task.attempt_count = get_settings().task_max_attempts
        task.lease_expires_at = utcnow() - timedelta(seconds=1)
        if timed_out:
            task.attempt_started_at = utcnow() - timedelta(seconds=get_settings().task_max_runtime_seconds + 1)
        db.commit()
    assert maintenance.recover_expired() == 1
    with get_session_factory()() as db:
        assert db.get(TaskRun, task_id).status == ("TIMED_OUT" if timed_out else "FAILED")
    assert_no_reservations()


def test_stale_worker_cannot_commit_business_output(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'fencing.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine)
    monkeypatch.setattr(base, "get_session_factory", lambda: factory)
    with factory() as db:
        db.add(TaskRun(task_id="fenced", task_type="DETECTION", status="QUEUED"))
        db.commit()

    def stale_business(db, task):
        with factory() as replacement:
            replacement.execute(update(TaskRun).where(TaskRun.task_id == task.task_id).values(lease_token="new-owner"))
            replacement.commit()
        db.add(DetectionRun(task_id=task.task_id))
        db.flush()
        return "STALE", {"should_not_exist": True}

    try:
        result = base.execute_managed_task("fenced", stale_business)
        assert result["status"] == "RUNNING"
        with factory() as db:
            assert db.get(TaskRun, "fenced").lease_token == "new-owner"
            assert db.query(DetectionRun).count() == 0
    finally:
        engine.dispose()


def test_business_cannot_commit_before_fenced_terminal_state(client, async_accept):
    task_id = accepted(client).json()["task_id"]

    def unsafe(db, task):
        db.add(DetectionRun(task_id=task.task_id))
        db.commit()
        return None, {}

    with pytest.raises(RuntimeError, match="fenced terminal commit"):
        base.execute_managed_task(task_id, unsafe)
    with get_session_factory()() as db:
        assert db.query(DetectionRun).count() == 0
        assert db.get(TaskRun, task_id).status == "FAILED"
    assert_no_reservations()


def test_upload_retry_reuses_dataset_and_removes_unused_file(client, async_accept, monkeypatch, tmp_path):
    from aiops_platform.api.routers import datasets
    monkeypatch.setattr(datasets, "_resolve_data_dir", lambda: tmp_path)
    kwargs = dict(headers={"Idempotency-Key": "upload-once"}, data={"dataset_name": "../display-name"},
                  files={"file": ("../../metrics.csv", b"timestamp,service_id,metric_name,metric_value\n")})
    first, second = [client.post("/api/datasets/upload", **kwargs) for _ in range(2)]
    assert first.status_code == second.status_code == 202
    assert first.json()["task"]["task_id"] == second.json()["task"]["task_id"]
    assert len(list(tmp_path.iterdir())) == 1
    assert Path(first.json()["task"]["input_refs"]["file_path"]).parent == tmp_path


def test_streamed_ingestion_deduplicates_across_batches(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "ingestion_batch_size", 1)
    content = b"timestamp,service_id,metric_name,metric_value\n2026-01-01T00:00:00Z,synthetic,cpu,1\n"
    content += b"2026-01-01T00:00:00Z,synthetic,cpu,1\n2026-01-01T00:00:01Z,synthetic,cpu,2\n"
    response = client.post("/api/datasets/upload", files={"file": ("metrics.csv", content)})
    assert response.status_code == 202
    assert response.json()["task"]["output_refs"]["metrics"] == 2
    assert response.json()["task"]["business_result_code"] == "PARTIAL_DATA_PROCESSED"


def test_oversized_upload_is_removed(client, monkeypatch, tmp_path):
    from aiops_platform.api.routers import datasets
    monkeypatch.setattr(datasets, "_resolve_data_dir", lambda: tmp_path)
    monkeypatch.setattr(get_settings(), "upload_max_bytes", 10)
    assert client.post("/api/datasets/upload", files={"file": ("m.csv", b"x" * 11)}).status_code == 413
    assert list(tmp_path.iterdir()) == []


def test_chunked_body_limit_without_content_length(monkeypatch):
    import asyncio
    from aiops_platform.core.upload_limit import UploadLimitMiddleware

    monkeypatch.setattr(get_settings(), "upload_max_bytes", 10)
    messages, consumed = [], []
    chunks = iter([b"x" * 32768, b"x" * 32768, b"x" * 32])

    async def receive():
        chunk = next(chunks)
        consumed.append(len(chunk))
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def send(message):
        messages.append(message)

    async def app(scope, receive, send):
        while (await receive()).get("more_body"):
            pass
        raise AssertionError("Oversized body reached application logic")

    asyncio.run(UploadLimitMiddleware(app)(
        {"type": "http", "path": "/api/datasets/upload", "headers": []}, receive, send))
    assert messages[0]["status"] == 413
    assert sum(consumed) == 65568


def test_existing_schema_upgrade_preserves_legacy_tasks(tmp_path):
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import inspect, text

    engine = create_engine(f"sqlite:///{tmp_path / 'migration.db'}")
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    try:
        with engine.connect() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "0002_add_users")
            connection.execute(text("INSERT INTO task_runs (task_id, task_type, status, progress, warning_count, attempt_count, created_at, updated_at) "
                                    "VALUES ('legacy', 'SAMPLE', 'SUCCEEDED', 100, 0, 1, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"))
            connection.commit()
            command.upgrade(config, "head")
            assert connection.execute(text("SELECT task_id, admission_reserved, owner_username FROM task_runs")).one() == ("legacy", 0, None)
            assert {"task_outbox", "task_submissions", "task_admission_counters"} <= set(inspect(connection).get_table_names())
            command.downgrade(config, "0002_add_users")
            assert connection.execute(text("SELECT task_id FROM task_runs")).scalar_one() == "legacy"
            command.upgrade(config, "head")
    finally:
        engine.dispose()


def test_durable_exporter_observes_separate_session_task_updates(client, async_accept):
    from aiops_platform.tasks.metrics_exporter import TaskCollector
    task_id = accepted(client).json()["task_id"]
    base.execute_managed_task(task_id, lambda *_: ("DONE", {}))
    metrics = {metric.name: metric for metric in TaskCollector().collect()}
    assert metrics["task_db_exporter_up"].samples[0].value == 1
    samples = metrics["task_db_records"].samples
    assert any(sample.labels == {"task_type": "SAMPLE", "status": "SUCCEEDED"} and sample.value == 1 for sample in samples)


def test_detection_batches_all_results_without_per_row_insert(client, async_accept, monkeypatch):
    from types import SimpleNamespace
    from sqlalchemy import event
    from aiops_platform.db.models_detection import DetectionResult
    from aiops_platform.db.session import get_engine
    from aiops_platform.tasks import detection

    now = utcnow()
    rows = [SimpleNamespace(subject_type="ENTITY_TIME_WINDOW", subject_id=f"synthetic-{i}", start_time=now,
                            end_time=now, raw_score=float(i), anomaly_score=.5, predicted_label="NORMAL",
                            source_refs={"synthetic": True}, attributes=None) for i in range(2001)]
    detector = SimpleNamespace(get_or_create_version=lambda _: None, detect=lambda *_: rows)
    monkeypatch.setattr(detection.registry, "get", lambda _: lambda: detector)
    monkeypatch.setattr(detection, "build_feature_block", lambda *_args, **_kwargs: SimpleNamespace(window_start=now, window_end=now))
    statements = []

    def capture(_conn, _cursor, statement, _params, _context, many):
        if statement.startswith("INSERT INTO detection_results"):
            statements.append(many)

    task_id = client.post("/api/tasks", json={"task_type": "DETECTION", "input": {"dataset_version_id": "synthetic"}}).json()["task_id"]
    event.listen(get_engine(), "before_cursor_execute", capture)
    try:
        base.execute_managed_task(task_id, detection._detection_business)
    finally:
        event.remove(get_engine(), "before_cursor_execute", capture)
    assert len(statements) == 3
    with get_session_factory()() as db:
        assert db.query(DetectionResult).count() == 2001
        assert db.get(TaskRun, task_id).output_refs["total"] == 2001


def test_append_local_ids_preserve_prefix_size_and_clock_regression_uniqueness(monkeypatch):
    from aiops_platform.core import ids

    monkeypatch.setattr(ids.time, "time_ns", lambda: 1_000_000)
    first = [ids.new_time_ordered_id("mrec") for _ in range(1000)]
    monkeypatch.setattr(ids.time, "time_ns", lambda: 2_000_000)
    later = ids.new_time_ordered_id("mrec")
    assert all(item.startswith("mrec_") and len(item) == len(ids.new_id("mrec")) for item in first)
    assert max(first) < later
    monkeypatch.setattr(ids.time, "time_ns", lambda: 1_000_000)
    assert len(set(first + [ids.new_time_ordered_id("mrec")])) == 1001
