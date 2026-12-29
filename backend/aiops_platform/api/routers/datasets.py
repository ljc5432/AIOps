"""Stage 1 数据集 API：登记/上传/查询质量/查询标准化 metrics/触发图构建。"""
from pathlib import Path
import hashlib

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...config import get_settings
from ...core.enums import ErrorCategory, TaskType
from ...core.errors import PlatformError
from ...core.time import utcnow
from ...core.ids import new_id
from ...db.models_data import (
    DatasetVersion,
    EntityMapping,
    GraphEdge,
    GraphNode,
    GraphSnapshot,
    IngestionBatch,
    MetricRecord,
    QualityIssue,
)
from ...db.session import get_db
from ...modules.data_processing.parsers import detect_format
from ...modules.data_processing.time_parser import parse_ts
from ..schemas import (
    BatchSummaryOut,
    DatasetCreateRequest,
    DatasetListOut,
    DatasetTaskResponse,
    DatasetVersionOut,
    EntityMappingListOut,
    EntityMappingOut,
    GraphEdgeOut,
    GraphNodeOut,
    GraphSnapshotOut,
    MetricListOut,
    MetricRecordOut,
    QualityIssueOut,
    QualityReportOut,
)
from .tasks import dispatch_task
from ...tasks.submission import SubmissionContext, submission_context, submit

router = APIRouter(prefix="/api/datasets", tags=["datasets"])


def _backend_root() -> Path:
    import aiops_platform

    return Path(aiops_platform.__file__).resolve().parent.parent


def _resolve_data_dir() -> Path:
    settings = get_settings()
    d = Path(settings.data_dir)
    if not d.is_absolute():
        d = _backend_root() / d
    d.mkdir(parents=True, exist_ok=True)
    return d


def _get_dsv_or_404(db: Session, dsv_id: str) -> DatasetVersion:
    dsv = db.get(DatasetVersion, dsv_id)
    if dsv is None:
        raise PlatformError(
            "DATASET_NOT_FOUND",
            f"数据集不存在: {dsv_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return dsv


def _map_entity_filter(db: Session, dataset_version_id: str, entity_id: str | None) -> str | None:
    """把外部 entity_id（如 payment-db）解析为内部 ent_ ID；已是 ent_ 前缀则直接用。"""
    if not entity_id:
        return None
    if entity_id.startswith("ent_"):
        return entity_id
    m = (
        db.query(EntityMapping)
        .filter_by(source_id=dataset_version_id, external_entity_id=entity_id)
        .first()
    )
    return m.entity_id if m else entity_id


@router.post("", status_code=202, response_model=DatasetTaskResponse)
def create_dataset(req: DatasetCreateRequest, db: Session = Depends(get_db),
                   context: SubmissionContext = Depends(submission_context)):
    input_refs = {}
    if req.auto_ingest and req.preset_scenario:
        if req.preset_scenario == "rcaeval":
            if not req.case_dir:
                raise PlatformError(
                    "MISSING_CASE_DIR",
                    "preset_scenario=rcaeval 需要 case_dir",
                    category=ErrorCategory.VALIDATION_ERROR,
                    http_status=400,
                )
            input_refs = {
                "source": "preset_rcaeval",
                "case_dir": req.case_dir,
                "case_meta": req.case_meta,
            }
        elif req.preset_scenario == "core_scenario":
            input_refs = {
                "source": "preset_core",
            }
        else:
            raise PlatformError(
                "UNSUPPORTED_PRESET",
                f"不支持的预置场景: {req.preset_scenario}",
                category=ErrorCategory.VALIDATION_ERROR,
                http_status=400,
            )
    def create_resource():
        dsv = DatasetVersion(dataset_name=req.dataset_name, version=req.version,
                             source_type=req.source_type or req.preset_scenario or "upload",
                             source_id=req.preset_scenario, created_at=utcnow())
        db.add(dsv)
        db.flush()
        return {**input_refs, "dataset_version_id": dsv.dataset_version_id}, dsv.dataset_version_id

    if req.auto_ingest and req.preset_scenario:
        task = dispatch_task(db, TaskType.DATA_INGESTION.value, None, context=context,
                             payload=req.model_dump(mode="json"), resource_factory=create_resource)
        resource_id = task.dataset_version_id
    else:
        def create_only():
            _, resource_id = create_resource()
            return None, resource_id
        task, resource_id, _ = submit(db, context, req.model_dump(mode="json"), create_only)
    dsv = db.get(DatasetVersion, resource_id)
    return DatasetTaskResponse(dataset=dsv, task=task)


@router.post("/upload", status_code=202, response_model=DatasetTaskResponse)
def upload_dataset(
    file: UploadFile = File(...),
    dataset_name: str = Form("upload"),
    db: Session = Depends(get_db),
    context: SubmissionContext = Depends(submission_context),
):
    # Display names never participate in storage paths, including dataset_name.
    if not 1 <= len(dataset_name) <= 128:
        raise PlatformError("INVALID_DATASET_NAME", "数据集名称长度须为 1–128", http_status=422)
    fmt = detect_format(file.filename or "")
    if fmt is None:
        raise PlatformError("UNSUPPORTED_FORMAT", "支持 CSV、JSON、JSONL 和 Parquet 文件", http_status=415)
    staging = _resolve_data_dir()
    saved = staging / f"{new_id('upload')}.{fmt}"
    size, digest = 0, hashlib.sha256()
    try:
        with saved.open("xb") as target:
            while chunk := file.file.read(1024 * 1024):
                size += len(chunk)
                if size > get_settings().upload_max_bytes:
                    raise PlatformError("UPLOAD_TOO_LARGE", "文件超过上传大小限制", http_status=413)
                digest.update(chunk)
                target.write(chunk)
        content_hash = digest.hexdigest()

        def create_resource():
            dsv = DatasetVersion(dataset_name=dataset_name, source_type="upload", source_id=saved.name,
                                 content_hash=content_hash, created_at=utcnow())
            db.add(dsv)
            db.flush()
            return {"dataset_version_id": dsv.dataset_version_id, "source": "upload", "file_path": str(saved),
                    "format": fmt, "content_hash": content_hash}, dsv.dataset_version_id

        task = dispatch_task(db, TaskType.DATA_INGESTION.value, None, context=context,
                             payload={"dataset_name": dataset_name, "format": fmt, "sha256": content_hash},
                             resource_factory=create_resource)
        if task.input_refs["file_path"] != str(saved):
            saved.unlink(missing_ok=True)  # Duplicate HTTP retry: retain only the original accepted file.
        return DatasetTaskResponse(dataset=db.get(DatasetVersion, task.dataset_version_id), task=task)
    except BaseException:
        db.rollback()
        # Preserve files whose task was already accepted (e.g. eager business failure).
        if not db.scalar(select(DatasetVersion.dataset_version_id).where(DatasetVersion.source_id == saved.name)):
            saved.unlink(missing_ok=True)
        raise


@router.get("", response_model=DatasetListOut)
def list_datasets(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(DatasetVersion)) or 0
    rows = db.scalars(
        select(DatasetVersion).order_by(DatasetVersion.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return DatasetListOut(total=total, items=list(rows))


@router.get("/{dsv_id}", response_model=DatasetVersionOut)
def get_dataset(dsv_id: str, db: Session = Depends(get_db)):
    return _get_dsv_or_404(db, dsv_id)


@router.get("/{dsv_id}/quality", response_model=QualityReportOut)
def get_quality(dsv_id: str, db: Session = Depends(get_db)):
    _get_dsv_or_404(db, dsv_id)
    batches = db.scalars(
        select(IngestionBatch).where(IngestionBatch.dataset_version_id == dsv_id)
    ).all()
    batch_ids = [b.batch_id for b in batches]
    issues: list[QualityIssue] = []
    if batch_ids:
        issues = db.scalars(
            select(QualityIssue).where(QualityIssue.batch_id.in_(batch_ids)).order_by(QualityIssue.id)
        ).all()
    summary = {
        "total_issues": len(issues),
        "by_code": {},
        "disposition": "OK" if not issues else "PARTIAL",
    }
    for iss in issues:
        summary["by_code"][iss.issue_code] = summary["by_code"].get(iss.issue_code, 0) + 1
        if iss.issue_code in ("IMPORT_BLOCKED_OR_NEEDS_MAPPING",):
            summary["disposition"] = "BLOCKED"
    return QualityReportOut(
        dataset_version_id=dsv_id,
        batches=[BatchSummaryOut.model_validate(b) for b in batches],
        issues=[QualityIssueOut.model_validate(i) for i in issues],
        summary=summary,
    )


@router.get("/{dsv_id}/metrics", response_model=MetricListOut)
def get_metrics(
    dsv_id: str,
    entity_id: str | None = Query(None, description="外部或内部实体 ID"),
    metric_name: str | None = Query(None),
    start: str | None = Query(None, description="ISO8601 或 Unix epoch"),
    end: str | None = Query(None, description="ISO8601 或 Unix epoch"),
    limit: int = Query(500, ge=1, le=5000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    _get_dsv_or_404(db, dsv_id)
    stmt = select(MetricRecord).where(MetricRecord.dataset_version_id == dsv_id)
    ent = _map_entity_filter(db, dsv_id, entity_id)
    if ent:
        stmt = stmt.where(MetricRecord.entity_id == ent)
    if metric_name:
        stmt = stmt.where(MetricRecord.metric_name == metric_name)
    if start:
        stmt = stmt.where(MetricRecord.event_time >= parse_ts(start))
    if end:
        stmt = stmt.where(MetricRecord.event_time <= parse_ts(end))
    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0
    rows = db.scalars(
        stmt.order_by(MetricRecord.event_time).offset(offset).limit(limit)
    ).all()
    return MetricListOut(total=total, items=[MetricRecordOut.model_validate(r) for r in rows])


@router.get("/{dsv_id}/entities", response_model=EntityMappingListOut)
def get_entities(dsv_id: str, db: Session = Depends(get_db)):
    """返回该数据集的实体映射列表（external_entity_id → entity_id / entity_type），只读。"""
    _get_dsv_or_404(db, dsv_id)
    rows = db.scalars(
        select(EntityMapping)
        .where(EntityMapping.source_id == dsv_id)
        .order_by(EntityMapping.mapping_id)
    ).all()
    return EntityMappingListOut(
        total=len(rows), items=[EntityMappingOut.model_validate(r) for r in rows]
    )


@router.post("/{dsv_id}/graph", status_code=202, response_model=DatasetTaskResponse)
def build_graph(dsv_id: str, db: Session = Depends(get_db),
                context: SubmissionContext = Depends(submission_context)):
    dsv = _get_dsv_or_404(db, dsv_id)
    input_refs = {"dataset_version_id": dsv_id}
    task = dispatch_task(db, TaskType.GRAPH_BUILD.value, input_refs, dsv_id, context=context)
    return DatasetTaskResponse(dataset=dsv, task=task)


@router.get("/{dsv_id}/graph", response_model=GraphSnapshotOut)
def get_graph(dsv_id: str, db: Session = Depends(get_db)):
    _get_dsv_or_404(db, dsv_id)
    snap = db.scalars(
        select(GraphSnapshot)
        .where(GraphSnapshot.dataset_version_id == dsv_id)
        .order_by(GraphSnapshot.created_at.desc())
        .limit(1)
    ).first()
    if snap is None:
        raise PlatformError(
            "GRAPH_NOT_FOUND",
            "该数据集尚无图快照，请先触发图构建",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    nodes = db.scalars(select(GraphNode).where(GraphNode.graph_snapshot_id == snap.graph_snapshot_id)).all()
    edges = db.scalars(select(GraphEdge).where(GraphEdge.graph_snapshot_id == snap.graph_snapshot_id)).all()
    return GraphSnapshotOut(
        graph_snapshot_id=snap.graph_snapshot_id,
        graph_type=snap.graph_type,
        node_count=snap.node_count,
        edge_count=snap.edge_count,
        window_start=snap.window_start,
        window_end=snap.window_end,
        created_at=snap.created_at,
        nodes=[GraphNodeOut.model_validate(n) for n in nodes],
        edges=[GraphEdgeOut.model_validate(e) for e in edges],
    )
