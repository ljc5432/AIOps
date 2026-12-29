"""验证 Stage 0 异步任务闭环：创建 → 执行 → 查询，状态与事件历史正确。"""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from aiops_platform.core.enums import TaskStatus
from aiops_platform.core.errors import PlatformError
from aiops_platform.core.time import utcnow
from aiops_platform.db.models import TaskEvent, TaskRun
from aiops_platform.db.models_detection import DetectionRun
from aiops_platform.db.session import get_session_factory
from aiops_platform.tasks import base


def test_sample_task_lifecycle(client):
    # 1. 创建任务
    create_resp = client.post("/api/tasks", json={"task_type": "SAMPLE", "input": {"k": "v"}})
    assert create_resp.status_code == 202
    task_id = create_resp.json()["task_id"]

    # eager 模式下任务已同步执行完成
    # 2. 查询详情
    detail = client.get(f"/api/tasks/{task_id}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["task_id"] == task_id
    assert body["task_type"] == "SAMPLE"
    assert body["status"] == "SUCCEEDED"
    assert body["business_result_code"] == "SAMPLE_DONE"
    assert body["output_refs"] is not None
    assert body["output_refs"]["input_echo"] == {"k": "v"}

    # 3. 事件历史存在且包含终态
    events = body["events"]
    assert len(events) >= 2
    statuses = [e["to_status"] for e in events]
    assert "RUNNING" in statuses
    assert "SUCCEEDED" in statuses

    # 4. 列表接口可见
    listing = client.get("/api/tasks")
    assert listing.status_code == 200
    assert listing.json()["total"] >= 1
    assert any(item["task_id"] == task_id for item in listing.json()["items"])


def test_unsupported_task_type_rejected(client):
    resp = client.post("/api/tasks", json={"task_type": "NOT_EXIST"})
    assert resp.status_code == 400
    assert resp.json()["error"]["error_code"] == "UNSUPPORTED_TASK_TYPE"


def test_task_not_found(client):
    resp = client.get("/api/tasks/task_does_not_exist")
    assert resp.status_code == 404
    assert resp.json()["error"]["error_code"] == "TASK_NOT_FOUND"


@pytest.mark.parametrize("status", [
    TaskStatus.RUNNING, TaskStatus.RETRY_WAIT, TaskStatus.CANCEL_REQUESTED,
    TaskStatus.SUCCEEDED, TaskStatus.PARTIAL_SUCCEEDED, TaskStatus.FAILED,
    TaskStatus.CANCELED, TaskStatus.TIMED_OUT,
])
def test_redelivery_does_not_change_existing_state(status, monkeypatch):
    with get_session_factory()() as db:
        db.add(TaskRun(
            task_id="old", task_type="SAMPLE", status=status.value, attempt_count=1,
            business_result_code="original", output_refs={"id": 1}, error_summary="previous",
        ))
        db.commit()
        updated_at = db.get(TaskRun, "old").updated_at

    business, metric = Mock(), Mock()
    monkeypatch.setattr(base, "record_task_run", metric)
    assert base.execute_managed_task("old", business) == {
        "task_id": "old", "status": status.value, "business_result_code": "original",
    }
    business.assert_not_called()
    metric.assert_not_called()
    with get_session_factory()() as db:
        task = db.get(TaskRun, "old")
        assert task.status == status.value and task.attempt_count == 1
        assert task.output_refs == {"id": 1} and task.error_summary == "previous"
        assert task.updated_at == updated_at and not task.events


def test_requeued_attempt_runs_once_and_retains_first_start():
    with get_session_factory()() as db:
        task = TaskRun(
            task_id="retry", task_type="SAMPLE", status="RETRY_WAIT",
            attempt_count=1, started_at=utcnow(),
        )
        db.add(task)
        db.commit()
        first_start = task.started_at
        base.transition(db, task, TaskStatus.QUEUED)
    business = Mock(return_value=("DONE", None))
    for _ in range(2):
        assert base.execute_managed_task("retry", business)["status"] == "SUCCEEDED"
    business.assert_called_once()
    with get_session_factory()() as db:
        task = db.get(TaskRun, "retry")
        assert task.attempt_count == 2 and task.started_at == first_start
        assert [(e.to_status, e.attempt) for e in task.events if e.to_status != "QUEUED"] == [
            ("RUNNING", 2), ("SUCCEEDED", 2),
        ]


@pytest.mark.parametrize("error", [ValueError("bad input"), PlatformError("INVALID", "bad input")])
def test_failed_attempt_rolls_back_and_cannot_be_replayed(error):
    with get_session_factory()() as db:
        db.add(TaskRun(task_id="fail", task_type="DETECTION", status="PENDING"))
        db.commit()

    def fail_after_flush(db, task):
        db.add(DetectionRun(task_id=task.task_id))
        db.flush()
        raise error

    with pytest.raises(type(error), match="bad input"):
        base.execute_managed_task("fail", fail_after_flush)
    business = Mock()
    assert base.execute_managed_task("fail", business)["status"] == "FAILED"
    business.assert_not_called()
    with get_session_factory()() as db:
        task = db.get(TaskRun, "fail")
        assert task.attempt_count == 1 and "bad input" in task.error_summary
        assert [e.to_status for e in task.events] == ["RUNNING", "FAILED"]
        assert db.query(DetectionRun).count() == 0


@pytest.mark.parametrize("message", ["短错误", "x" * 255, "错误🔧" * 150, "错误🔧" * 10000])
def test_long_failure_saves_terminal_state_and_bounded_summaries(message):
    with get_session_factory()() as db:
        db.add(TaskRun(task_id="long-error", task_type="SAMPLE", status="QUEUED"))
        db.commit()

    def fail(db, task):
        db.add(DetectionRun(task_id=task.task_id))
        db.flush()
        raise ValueError(message)

    with pytest.raises(ValueError) as error:
        base.execute_managed_task("long-error", fail)
    assert str(error.value) == message
    summary = f"ValueError: {message}"
    with get_session_factory()() as db:
        task = db.get(TaskRun, "long-error")
        assert task.status == "FAILED" and task.finished_at is not None and task.attempt_count == 1
        assert db.query(DetectionRun).count() == 0
        events = db.query(TaskEvent).filter_by(task_id=task.task_id).order_by(TaskEvent.id).all()
        assert [event.to_status for event in events] == ["RUNNING", "FAILED"]
        assert 0 < len(events[-1].reason) <= 255
        assert events[-1].reason == (summary if len(summary) <= 255 else summary[:252] + "...")
        assert task.error_summary == (summary if len(summary) <= 8192 else summary[:8189] + "...")
        assert len(task.error_summary.encode("utf-8")) < 65536


def test_transition_bounds_non_failure_reason_without_changing_short_text():
    with get_session_factory()() as db:
        task = TaskRun(task_id="event-limit", task_type="SAMPLE", status="PENDING")
        db.add(task)
        db.commit()
        base.transition(db, task, TaskStatus.QUEUED, reason="排队" * 200)
        base.transition(db, task, TaskStatus.RUNNING, reason="worker starts")
        assert len(task.events[0].reason) == 255 and task.events[0].reason.endswith("...")
        assert task.events[1].reason == "worker starts"


def test_concurrent_workers_claim_the_same_queued_task_once(tmp_path, monkeypatch):
    """两个独立连接均先读到 QUEUED，验证条件更新能阻止重复执行。"""
    both_read = Barrier(2, timeout=10)

    class WorkerSession(Session):
        def get(self, entity, ident, **kwargs):
            task = super().get(entity, ident, **kwargs)
            if entity is TaskRun:
                assert task.status == "QUEUED"
                both_read.wait()
            return task

    # 常规测试的 StaticPool 共用一条连接，不能用来验证多个 worker 各自的提交。
    engine = create_engine(f"sqlite:///{tmp_path / 'workers.db'}")
    try:
        TaskRun.__table__.create(engine)
        TaskEvent.__table__.create(engine)
        with Session(engine) as db:
            db.add(TaskRun(task_id="race", task_type="SAMPLE", status="QUEUED"))
            db.commit()
        factory = sessionmaker(bind=engine, class_=WorkerSession)
        monkeypatch.setattr(base, "get_session_factory", lambda: factory)
        business = Mock(return_value=("DONE", {"id": 1}))
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: base.execute_managed_task("race", business), range(2)))
        business.assert_called_once()
        assert all(r["status"] in {"RUNNING", "SUCCEEDED"} for r in results)
        assert any(r["status"] == "SUCCEEDED" for r in results)
        with Session(engine) as db:
            task = db.get(TaskRun, "race")
            assert task.attempt_count == 1 and task.output_refs == {"id": 1}
            assert [(e.from_status, e.to_status) for e in task.events] == [
                ("QUEUED", "RUNNING"), ("RUNNING", "SUCCEEDED"),
            ]
    finally:
        engine.dispose()
