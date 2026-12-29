"""Stage 3 关联分析 API：触发分析、查询运行列表与详情（含事件 + 候选）。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory, TaskType
from ...core.errors import PlatformError
from ...db.models_correlation import (
    AnomalyEvent,
    CorrelationEvaluation,
    CorrelationRun,
    RootCauseCandidate,
)
from ...db.models_data import EntityMapping
from ...db.models_detection import DetectionRun
from ...db.session import get_db
from ..schemas import (
    AnomalyEventOut,
    CorrelationEvaluationOut,
    CorrelationRunCreate,
    CorrelationRunDetailOut,
    CorrelationRunListOut,
    CorrelationRunOut,
    RootCauseCandidateOut,
    TaskRunOut,
)
from .tasks import dispatch_task
from ...tasks.submission import SubmissionContext, submission_context

router = APIRouter(prefix="/api/correlation", tags=["correlation"])


def _run_or_404(db: Session, run_id: str) -> CorrelationRun:
    run = db.get(CorrelationRun, run_id)
    if run is None:
        raise PlatformError(
            "CORRELATION_RUN_NOT_FOUND",
            f"关联运行不存在: {run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return run


@router.post("/runs", status_code=202, response_model=TaskRunOut)
def create_correlation_run(req: CorrelationRunCreate, db: Session = Depends(get_db),
                         context: SubmissionContext = Depends(submission_context)):
    det_run = db.get(DetectionRun, req.detection_run_id)
    if det_run is None:
        raise PlatformError(
            "DETECTION_RUN_NOT_FOUND",
            f"检测运行不存在: {req.detection_run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return dispatch_task(
        db,
        TaskType.ROOT_CAUSE_ANALYSIS.value,
        {"detection_run_id": req.detection_run_id},
        dataset_version_id=det_run.dataset_version_id,
        context=context,
    )


@router.get("/runs", response_model=CorrelationRunListOut)
def list_runs(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(CorrelationRun)) or 0
    rows = db.scalars(
        select(CorrelationRun).order_by(CorrelationRun.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return CorrelationRunListOut(total=total, items=list(rows))


@router.get("/runs/{run_id}/evaluation", response_model=CorrelationEvaluationOut | None)
def get_evaluation(run_id: str, db: Session = Depends(get_db)):
    """返回该关联运行最新的根因 Top-k 离线评价；未评价时返回 null。"""
    _run_or_404(db, run_id)
    return db.scalars(
        select(CorrelationEvaluation)
        .where(CorrelationEvaluation.correlation_run_id == run_id)
        .order_by(CorrelationEvaluation.created_at.desc())
        .limit(1)
    ).first()


@router.get("/runs/{run_id}", response_model=CorrelationRunDetailOut)
def get_run(run_id: str, db: Session = Depends(get_db)):
    run = _run_or_404(db, run_id)
    events = (
        db.query(AnomalyEvent)
        .filter_by(correlation_run_id=run_id)
        .order_by(AnomalyEvent.event_start, AnomalyEvent.anomaly_event_id)
        .all()
    )
    candidates = (
        db.query(RootCauseCandidate)
        .filter_by(correlation_run_id=run_id)
        .order_by(RootCauseCandidate.rank)
        .all()
    )
    # 把内部 ent_ 解析为用户可读的外部实体名（与 DetectionView 的 subject_name 做法一致）
    name_map: dict[str, str] = {}
    if run.dataset_version_id:
        mappings = db.query(EntityMapping).filter_by(source_id=run.dataset_version_id).all()
        name_map = {m.entity_id: m.external_entity_id for m in mappings}
    for ev in events:
        ev.participant_names = [name_map.get(e, e) for e in (ev.participant_entities or [])]
    for c in candidates:
        c.entity_name = name_map.get(c.entity_id)
    return CorrelationRunDetailOut(run=run, events=events, candidates=candidates)
