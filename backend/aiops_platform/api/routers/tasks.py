"""任务相关 API：创建、查询详情、列表。见 0.4 §9。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from sqlalchemy.orm import selectinload
from collections.abc import Callable

from ...core.enums import ErrorCategory, TaskStatus, TaskType
from ...core.errors import PlatformError
from ...core.ids import new_id
from ...db.models import TaskEvent, TaskOutbox, TaskRun
from ...db.session import get_db
from ...tasks.base import transition
from ...tasks.correlation import run_correlation_analysis
from ...tasks.detection import run_detection
from ...tasks.diagnosis import run_diagnosis_analysis
from ...tasks.ingestion import run_data_ingestion, run_graph_build
from ...tasks.sample import run_sample_task
from ...tasks.celery_app import celery_app
from ...tasks.submission import SubmissionContext, reserve, submission_context, submit
from ..deps import CurrentUser, get_current_user
from ..schemas import TaskCreateRequest, TaskListOut, TaskRunOut

router = APIRouter(prefix="/api/tasks", tags=["tasks"])

# 任务类型 → Celery 任务 的分发表。
TASK_DISPATCH = {
    TaskType.SAMPLE.value: run_sample_task,
    TaskType.DATA_INGESTION.value: run_data_ingestion,
    TaskType.GRAPH_BUILD.value: run_graph_build,
    TaskType.DETECTION.value: run_detection,
    TaskType.ROOT_CAUSE_ANALYSIS.value: run_correlation_analysis,
    TaskType.DIAGNOSIS.value: run_diagnosis_analysis,
}


def _enqueue(task: TaskRun) -> None:
    task_type = TaskType(task.task_type) if task.task_type in TaskType.__members__.values() else None
    celery_task = TASK_DISPATCH.get(task.task_type)
    if celery_task is None:
        raise PlatformError(
            "UNSUPPORTED_TASK_TYPE",
            f"暂不支持的任务类型: {task.task_type}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    try:
        celery_task.delay(task.task_id)
    except Exception as e:  # noqa: BLE001
        raise PlatformError(
            "TASK_ENQUEUE_FAILED",
            f"任务投递失败: {e}",
            category=ErrorCategory.DEPENDENCY_ERROR,
            retryable=True,
            http_status=503,
        ) from e


def dispatch_task(
    db: Session, task_type: str, input_refs: dict | None, dataset_version_id: str | None = None,
    *, context: SubmissionContext | None = None, payload=None,
    resource_factory: Callable[[], tuple[dict, str]] | None = None,
) -> TaskRun:
    """Persist accepted work atomically; the independent outbox publisher delivers it."""
    if task_type not in TASK_DISPATCH:
        raise PlatformError("UNSUPPORTED_TASK_TYPE", f"暂不支持的任务类型: {task_type}", http_status=400)
    owner = context.owner if context else "anonymous"

    def create():
        reserve(db, task_type, owner)
        refs, resource_id = (resource_factory() if resource_factory else (input_refs, dataset_version_id))
        task = TaskRun(task_id=new_id("task"), task_type=task_type, status=TaskStatus.PENDING.value,
                       input_refs=refs, dataset_version_id=resource_id, correlation_id=new_id("corr"),
                       owner_username=owner, admission_reserved=True)
        db.add(task)
        db.flush()
        db.add(TaskEvent(task_id=task.task_id, to_status=TaskStatus.PENDING.value, reason="任务创建"))
        transition(db, task, TaskStatus.QUEUED, reason="已持久化，等待投递", commit=False)
        db.add(TaskOutbox(task_id=task.task_id))
        return task, resource_id

    fingerprint = payload if payload is not None else {"task_type": task_type, "input": input_refs,
                                                       "dataset_version_id": dataset_version_id}
    task, _, created = submit(db, context, fingerprint, create)
    # Eager mode is only for functional tests/local smoke. Normal HTTP never waits on the broker.
    if created and celery_app.conf.task_always_eager:
        _enqueue(task)
    db.refresh(task)
    return task


@router.post("", status_code=202, response_model=TaskRunOut)
def create_task(req: TaskCreateRequest, db: Session = Depends(get_db),
                context: SubmissionContext = Depends(submission_context)):
    return dispatch_task(db, req.task_type, req.input, context=context)


@router.get("/{task_id}", response_model=TaskRunOut)
def get_task(task_id: str, db: Session = Depends(get_db), user: CurrentUser = Depends(get_current_user)):
    task = db.get(TaskRun, task_id)
    if task is None or (user.role != "admin" and task.owner_username != user.username):
        raise PlatformError(
            "TASK_NOT_FOUND",
            f"任务不存在: {task_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return task


@router.get("", response_model=TaskListOut)
def list_tasks(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(get_current_user),
):
    stmt = select(TaskRun)
    if user.role != "admin":
        stmt = stmt.where(TaskRun.owner_username == user.username)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(stmt.options(selectinload(TaskRun.events))
                      .order_by(TaskRun.created_at.desc(), TaskRun.task_id.desc()).offset(offset).limit(limit)).all()
    return TaskListOut(total=total, items=list(rows))
