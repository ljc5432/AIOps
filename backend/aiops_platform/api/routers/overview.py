"""态势总览 API：单次请求返回全链路计数、关键 KPI 与最新运行，供 /overview 大屏消费。

只读聚合，不触发任务、不读取真值目录；评价 KPI 取自离线评价脚本写入的评价表。
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...db.models_correlation import CorrelationEvaluation, CorrelationRun
from ...db.models_data import (
    DatasetVersion,
    EntityMapping,
    EventRecord,
    LogRecord,
    MetricRecord,
    QualityIssue,
    SpanRecord,
)
from ...db.models_detection import DetectionEvaluation, DetectionResult, DetectionRun
from ...db.models_diagnosis import DiagnosisRun
from ...db.models_knowledge import KnowledgeDocument
from ...db.session import get_db
from ..schemas import (
    CorrelationEvaluationOut,
    DetectionEvaluationOut,
    DetectionRunOut,
    DiagnosisRunOut,
    OverviewKpiOut,
    OverviewLatestOut,
    OverviewSummaryOut,
)
from ..schemas import CorrelationRunOut

router = APIRouter(prefix="/api/overview", tags=["overview"])


def _count(db: Session, model, **filters) -> int:
    stmt = select(func.count()).select_from(model)
    if filters:
        stmt = stmt.where(*[getattr(model, k) == v for k, v in filters.items()])
    return db.scalar(stmt) or 0


def _kpi(key: str, label: str, value, unit: str | None = None, hint: str | None = None) -> OverviewKpiOut:
    return OverviewKpiOut(key=key, label=label, value=value, unit=unit, hint=hint)


@router.get("/summary", response_model=OverviewSummaryOut)
def get_summary(
    dataset_version_id: str | None = Query(None, description="缺省取最新数据集"),
    db: Session = Depends(get_db),
):
    dsv = (
        db.get(DatasetVersion, dataset_version_id)
        if dataset_version_id
        else db.scalars(select(DatasetVersion).order_by(DatasetVersion.created_at.desc()).limit(1)).first()
    )
    dsv_id = dsv.dataset_version_id if dsv else None
    scope = {"dataset_version_id": dsv_id} if dsv_id else {}

    det_ids_stmt = select(DetectionRun.detection_run_id)
    corr_ids_stmt = select(CorrelationRun.correlation_run_id)
    if dsv_id:
        det_ids_stmt = det_ids_stmt.where(DetectionRun.dataset_version_id == dsv_id)
        corr_ids_stmt = corr_ids_stmt.where(CorrelationRun.dataset_version_id == dsv_id)

    counts = {
        "entities": _count(db, EntityMapping, **({"source_id": dsv_id} if dsv_id else {})),
        "metrics": _count(db, MetricRecord, **scope),
        "logs": _count(db, LogRecord, **scope),
        "spans": _count(db, SpanRecord, **scope),
        "events": _count(db, EventRecord, **scope),
        "knowledge_documents": _count(db, KnowledgeDocument),
        "quality_issues": _count(db, QualityIssue),
        "detection_runs": _count(db, DetectionRun, **scope),
        "detection_results": db.scalar(
            select(func.count())
            .select_from(DetectionResult)
            .where(DetectionResult.detection_run_id.in_(det_ids_stmt))
        )
        or 0,
        "correlation_runs": _count(db, CorrelationRun, **scope),
        "diagnosis_runs": db.scalar(
            select(func.count())
            .select_from(DiagnosisRun)
            .where(DiagnosisRun.correlation_run_id.in_(corr_ids_stmt))
        )
        or 0,
    }

    det_run = db.scalars(
        select(DetectionRun)
        .where(*[getattr(DetectionRun, k) == v for k, v in scope.items()])
        .order_by(DetectionRun.created_at.desc())
        .limit(1)
    ).first()
    corr_run = db.scalars(
        select(CorrelationRun)
        .where(*[getattr(CorrelationRun, k) == v for k, v in scope.items()])
        .order_by(CorrelationRun.created_at.desc())
        .limit(1)
    ).first()

    diag_run = db.scalars(
        select(DiagnosisRun)
        .where(DiagnosisRun.correlation_run_id.in_(corr_ids_stmt))
        .order_by(DiagnosisRun.created_at.desc())
        .limit(1)
    ).first()

    det_eval = (
        db.scalars(
            select(DetectionEvaluation)
            .where(DetectionEvaluation.detection_run_id == det_run.detection_run_id)
            .order_by(DetectionEvaluation.created_at.desc())
            .limit(1)
        ).first()
        if det_run
        else None
    )
    corr_eval = (
        db.scalars(
            select(CorrelationEvaluation)
            .where(CorrelationEvaluation.correlation_run_id == corr_run.correlation_run_id)
            .order_by(CorrelationEvaluation.created_at.desc())
            .limit(1)
        ).first()
        if corr_run
        else None
    )

    kpis: list[OverviewKpiOut] = []
    summary = (det_run.result_summary or {}) if det_run else {}
    total = summary.get("total")
    anomalous = summary.get("anomalous")
    kpis.append(
        _kpi(
            "detection_coverage",
            "异常判定占比",
            round(anomalous / total, 4) if total else None,
            "ratio",
            f"{anomalous}/{total}" if total else "暂无检测运行",
        )
    )

    det_metrics = (det_eval.metrics or {}) if det_eval else {}
    for key, label in (
        ("precision", "Precision"),
        ("recall", "Recall"),
        ("f1", "F1"),
        ("auc_roc", "AUC-ROC"),
    ):
        kpis.append(
            _kpi(key, label, det_metrics.get(key), "score", "离线真值评价" if det_eval else "待评价")
        )

    corr_metrics = (corr_eval.metrics or {}) if corr_eval else {}
    kpis.append(
        _kpi(
            "root_cause_rank",
            "根因命中排名",
            corr_metrics.get("root_cause_rank"),
            "rank",
            f"Top1={corr_metrics.get('predicted_top1')}" if corr_eval else "待评价",
        )
    )
    kpis.append(
        _kpi(
            "evidence_count",
            "诊断证据数",
            len((diag_run.report or {}).get("evidence", [])) if diag_run else None,
            "条",
            "最新诊断报告",
        )
    )

    return OverviewSummaryOut(
        dataset=dsv,
        counts=counts,
        kpis=[k for k in kpis],
        latest=OverviewLatestOut(
            detection=DetectionRunOut.model_validate(det_run) if det_run else None,
            correlation=CorrelationRunOut.model_validate(corr_run) if corr_run else None,
            diagnosis=DiagnosisRunOut.model_validate(diag_run) if diag_run else None,
        ),
        detection_evaluation=DetectionEvaluationOut.model_validate(det_eval) if det_eval else None,
        correlation_evaluation=CorrelationEvaluationOut.model_validate(corr_eval) if corr_eval else None,
    )
