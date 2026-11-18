"""任务相关 API：创建、查询详情、列表。见 0.4 §9。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory, TaskStatus, TaskType
from ...core.errors import PlatformError
from ...core.ids import new_id
from ...db.models import TaskEvent, TaskRun
from ...db.session import get_db
from ...tasks.base import transition
from ...tasks.correlation import run_correlation_analysis
from ...tasks.detection import run_detection
from ...tasks.diagnosis import run_diagnosis_analysis
from ...tasks.ingestion import run_data_ingestion, run_graph_build
from ...tasks.sample import run_sample_task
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
    db: Session, task_type: str, input_refs: dict | None, dataset_version_id: str | None = None
) -> TaskRun:
    """创建 TaskRun 并投递到 Celery，返回任务（供其他路由复用）。"""
    task_id = new_id("task")
    task = TaskRun(
        task_id=task_id,
        task_type=task_type,
        status=TaskStatus.PENDING.value,
        input_refs=input_refs,
        dataset_version_id=dataset_version_id,
        correlation_id=new_id("corr"),
    )
    db.add(task)
    db.flush()
    db.add(TaskEvent(task_id=task_id, to_status=TaskStatus.PENDING.value, reason="任务创建"))
    db.commit()
    db.refresh(task)
    # 投递前标记 QUEUED，保证 eager/async 均形成 PENDING→QUEUED→RUNNING→SUCCEEDED 事件链
    transition(db, task, TaskStatus.QUEUED, reason="已投递到 Celery")
    try:
        _enqueue(task)
    except PlatformError as e:
        transition(db, task, TaskStatus.FAILED, reason=e.message, error_summary=e.message)
        raise
    # eager 模式下 .delay() 已同步执行完成，刷新拿到终态；异步模式保持 QUEUED
    db.refresh(task)
    return task


@router.post("", status_code=202, response_model=TaskRunOut)
def create_task(req: TaskCreateRequest, db: Session = Depends(get_db)):
    return dispatch_task(db, req.task_type, req.input)


@router.get("/{task_id}", response_model=TaskRunOut)
def get_task(task_id: str, db: Session = Depends(get_db)):
    task = db.get(TaskRun, task_id)
    if task is None:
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
):
    total = db.scalar(select(func.count()).select_from(TaskRun)) or 0
    rows = db.scalars(select(TaskRun).order_by(TaskRun.created_at.desc()).offset(offset).limit(limit)).all()
    return TaskListOut(total=total, items=list(rows))
