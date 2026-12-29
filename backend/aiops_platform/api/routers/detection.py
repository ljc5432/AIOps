"""Stage 2 检测 API：检测器枚举、创建检测运行、查询运行与结果。"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory, TaskType
from ...core.errors import PlatformError
from ...db.models_data import EntityMapping
from ...db.models_detection import DetectionEvaluation, DetectionResult, DetectionRun
from ...db.session import get_db
from ...modules.detection import load_detectors, registry
from ..schemas import (
    DetectionEvaluationOut,
    DetectionHeatmapOut,
    DetectionResultListOut,
    DetectionResultOut,
    DetectionRunCreate,
    DetectionRunListOut,
    DetectionRunOut,
    DetectorOut,
    TaskRunOut,
)
from .tasks import dispatch_task
from ...tasks.submission import SubmissionContext, submission_context

router = APIRouter(prefix="/api/detection", tags=["detection"])


def _run_or_404(db: Session, run_id: str) -> DetectionRun:
    run = db.get(DetectionRun, run_id)
    if run is None:
        raise PlatformError(
            "DETECTION_RUN_NOT_FOUND",
            f"检测运行不存在: {run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return run


@router.get("/detectors", response_model=list[DetectorOut])
def list_detectors():
    load_detectors()
    return registry.list()


@router.post("/runs", status_code=202, response_model=TaskRunOut)
def create_detection_run(req: DetectionRunCreate, db: Session = Depends(get_db),
                         context: SubmissionContext = Depends(submission_context)):
    input_refs: dict = {
        "dataset_version_id": req.dataset_version_id,
        "detector_key": req.detector_key,
        "config": req.config,
    }
    if req.window_start is not None:
        input_refs["window_start"] = req.window_start.isoformat()
    if req.window_end is not None:
        input_refs["window_end"] = req.window_end.isoformat()
    return dispatch_task(
        db, TaskType.DETECTION.value, input_refs, dataset_version_id=req.dataset_version_id, context=context
    )


@router.get("/runs", response_model=DetectionRunListOut)
def list_runs(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(DetectionRun)) or 0
    rows = db.scalars(
        select(DetectionRun).order_by(DetectionRun.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return DetectionRunListOut(total=total, items=list(rows))


@router.get("/runs/{run_id}", response_model=DetectionRunOut)
def get_run(run_id: str, db: Session = Depends(get_db)):
    return _run_or_404(db, run_id)


@router.get("/runs/{run_id}/evaluation", response_model=DetectionEvaluationOut | None)
def get_evaluation(run_id: str, db: Session = Depends(get_db)):
    """返回该检测运行最新的离线评价；未评价时返回 null（前端展示"待评价"）。"""
    _run_or_404(db, run_id)
    return db.scalars(
        select(DetectionEvaluation)
        .where(DetectionEvaluation.detection_run_id == run_id)
        .order_by(DetectionEvaluation.created_at.desc())
        .limit(1)
    ).first()


@router.get("/runs/{run_id}/heatmap", response_model=DetectionHeatmapOut)
def get_heatmap(run_id: str, db: Session = Depends(get_db)):
    """主体 × 时间异常分数矩阵，供热力矩阵 / 时间银河带图直接消费。"""
    run = _run_or_404(db, run_id)
    name_map: dict[str, str] = {}
    if run.dataset_version_id:
        mappings = db.query(EntityMapping).filter_by(source_id=run.dataset_version_id).all()
        name_map = {m.entity_id: m.external_entity_id for m in mappings}

    rows = db.query(DetectionResult).filter_by(detection_run_id=run_id).all()
    times = sorted({r.start_time.replace(second=0, microsecond=0) for r in rows})
    entity_ids = sorted({r.subject_id for r in rows}, key=lambda e: name_map.get(e, e))
    entities = [name_map.get(e, e) for e in entity_ids]

    t_index = {t: i for i, t in enumerate(times)}
    e_index = {e: i for i, e in enumerate(entity_ids)}
    values: list[list[float | None]] = [[None] * len(times) for _ in entity_ids]
    labels: list[list[str | None]] = [[None] * len(times) for _ in entity_ids]
    for r in rows:
        t = r.start_time.replace(second=0, microsecond=0)
        i = e_index[r.subject_id]
        j = t_index[t]
        values[i][j] = r.anomaly_score
        labels[i][j] = r.predicted_label

    return DetectionHeatmapOut(
        detection_run_id=run_id,
        entities=entities,
        entity_ids=entity_ids,
        times=times,
        values=values,
        labels=labels,
    )


@router.get("/runs/{run_id}/results", response_model=DetectionResultListOut)
def list_results(
    run_id: str,
    entity_id: str | None = None,
    predicted_label: str | None = None,
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    run = _run_or_404(db, run_id)
    stmt = select(DetectionResult).where(DetectionResult.detection_run_id == run_id)
    if entity_id:
        stmt = stmt.where(DetectionResult.subject_id == entity_id)
    if predicted_label:
        stmt = stmt.where(DetectionResult.predicted_label == predicted_label)
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(DetectionResult.start_time, DetectionResult.subject_id).offset(offset).limit(limit)
    ).all()
    # 把内部 ent_ ID 解析为用户可读的外部实体名（如 payment-db），避免前端展示 hex 乱码
    name_map: dict[str, str] = {}
    if run.dataset_version_id:
        mappings = db.query(EntityMapping).filter_by(source_id=run.dataset_version_id).all()
        name_map = {m.entity_id: m.external_entity_id for m in mappings}
    for row in rows:
        row.subject_name = name_map.get(row.subject_id)
    return DetectionResultListOut(total=total, items=list(rows))
