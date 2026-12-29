"""Stage 2 任务：异常检测（DETECTION）。

复用 ``execute_managed_task``：业务函数负责加载数据 → 构建特征 → 调用检测器 → 持久化
``DetectionRun`` / ``DetectionResult``，返回 (business_result_code, output_refs)。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import insert

from ..db.session import persist

from ..core.enums import BusinessResultCode
from ..core.ids import new_time_ordered_id
from ..core.time import utcnow
from ..db.models import TaskRun
from ..db.models_detection import DetectionResult, DetectionRun
from ..modules.detection import load_detectors, registry
from ..modules.detection.features import build_feature_block
from .base import execute_managed_task
from .celery_app import celery_app

load_detectors()  # 模块导入时注册检测器（幂等）


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    if isinstance(value, datetime):
        return value
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def _detection_business(db: Session, task: TaskRun) -> tuple[str, dict]:
    refs = task.input_refs or {}
    dsv_id = refs.get("dataset_version_id")
    detector_key = refs.get("detector_key") or "statistical_zscore"
    config = refs.get("config") or {}
    window_start = _parse_dt(refs.get("window_start"))
    window_end = _parse_dt(refs.get("window_end"))
    if not dsv_id:
        raise ValueError("input_refs 缺少 dataset_version_id")

    detector_cls = registry.get(detector_key)
    detector = detector_cls()
    detector_version_id = detector.get_or_create_version(db)

    run = DetectionRun(
        task_id=task.task_id,
        dataset_version_id=dsv_id,
        detector_version_id=detector_version_id,
        detector_key=detector_key,
        config=config,
        started_at=utcnow(),
    )
    db.add(run)
    db.flush()

    fb = build_feature_block(db, dsv_id, window_start=window_start, window_end=window_end)
    run.window_start = fb.window_start
    run.window_end = fb.window_end
    rows = detector.detect(fb, config)

    anomalous = 0
    batch: list[dict] = []
    for r in rows:
        if r.predicted_label == "ANOMALOUS":
            anomalous += 1
        batch.append(
            dict(
                detection_result_id=new_time_ordered_id("dres"),
                detection_run_id=run.detection_run_id,
                detector_version_id=detector_version_id,
                subject_type=r.subject_type,
                subject_id=r.subject_id,
                start_time=r.start_time,
                end_time=r.end_time,
                raw_score=r.raw_score,
                anomaly_score=r.anomaly_score,
                predicted_label=r.predicted_label,
                source_refs=r.source_refs,
                attributes=r.attributes,
            )
        )
        if len(batch) >= 1000:
            db.execute(insert(DetectionResult.__table__), batch)
            batch.clear()
    if batch:
        db.execute(insert(DetectionResult.__table__), batch)
    run.finished_at = utcnow()
    run.result_summary = {"total": len(rows), "anomalous": anomalous}
    persist(db)

    code = (
        BusinessResultCode.ANOMALY_DETECTED.value
        if anomalous > 0
        else BusinessResultCode.NO_ANOMALY_DETECTED.value
    )
    return code, {
        "detection_run_id": run.detection_run_id,
        "dataset_version_id": dsv_id,
        "detector_key": detector_key,
        "total": len(rows),
        "anomalous": anomalous,
    }


@celery_app.task(name="detection.run_detection")
def run_detection(task_id: str) -> dict:
    return execute_managed_task(task_id, _detection_business)
