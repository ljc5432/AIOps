"""Stage 3 任务：异常关联与根因候选分析（ROOT_CAUSE_ANALYSIS）。

复用 ``execute_managed_task``：业务函数加载 DetectionRun 的异常结果 + 该数据集的
GraphSnapshot / EventRecord，调用 ``modules.correlation`` 纯函数，持久化
``CorrelationRun`` / ``AnomalyEvent`` / ``RootCauseCandidate``，返回
``(business_result_code, output_refs)``。无异常时不产出事件/候选，code=NO_ROOT_CAUSE_CANDIDATE。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ..db.session import persist

from ..core.enums import BusinessResultCode
from ..core.time import utcnow
from ..db.models import TaskRun
from ..db.models_correlation import AnomalyEvent, CorrelationRun, RootCauseCandidate
from ..db.models_data import EventRecord, GraphEdge, GraphSnapshot
from ..db.models_detection import DetectionResult, DetectionRun
from ..modules.correlation import (
    AlertEvent,
    AnomalyPoint,
    build_adjacency,
    organize_anomaly_events,
    rank_candidates,
)
from .base import execute_managed_task
from .celery_app import celery_app


def _correlation_business(db: Session, task: TaskRun) -> tuple[str | None, dict]:
    refs = task.input_refs or {}
    detection_run_id = refs.get("detection_run_id")
    if not detection_run_id:
        raise ValueError("input_refs 缺少 detection_run_id")

    det_run = db.get(DetectionRun, detection_run_id)
    if det_run is None:
        raise ValueError(f"detection_run 不存在: {detection_run_id}")
    dsv_id = det_run.dataset_version_id

    # 1) 加载异常检测结果（仅 ANOMALOUS）
    anomalous_rows = (
        db.query(DetectionResult)
        .filter(
            DetectionResult.detection_run_id == detection_run_id,
            DetectionResult.predicted_label == "ANOMALOUS",
        )
        .all()
    )

    # 先创建关联运行记录（即使无异常也保留可追溯的运行壳）
    run = CorrelationRun(
        task_id=task.task_id,
        detection_run_id=detection_run_id,
        dataset_version_id=dsv_id,
        started_at=utcnow(),
    )
    db.add(run)
    db.flush()

    if not anomalous_rows:
        # AC7：无异常 → 不产出事件/候选，终态 SUCCEEDED + NO_ROOT_CAUSE_CANDIDATE
        run.finished_at = utcnow()
        run.result_summary = {"events": 0, "candidates": 0}
        persist(db)
        return BusinessResultCode.NO_ROOT_CAUSE_CANDIDATE.value, {
            "correlation_run_id": run.correlation_run_id,
            "detection_run_id": detection_run_id,
            "dataset_version_id": dsv_id,
            "events": 0,
            "candidates": 0,
        }

    points = [
        AnomalyPoint(
            entity_id=r.subject_id,
            start_time=r.start_time,
            end_time=r.end_time,
            anomaly_score=r.anomaly_score or 0.0,
            source_refs={**(r.source_refs or {}), "raw_score": r.raw_score},
        )
        for r in anomalous_rows
    ]

    # 2) 加载最新图快照 → 邻接（无图时为空，ranker 自动降级，AC6）
    adjacency: dict[str, set[str]] = {}
    if dsv_id:
        snapshot = (
            db.query(GraphSnapshot)
            .filter_by(dataset_version_id=dsv_id)
            .order_by(GraphSnapshot.created_at.desc())
            .first()
        )
        if snapshot is not None:
            edge_rows = db.query(GraphEdge).filter_by(graph_snapshot_id=snapshot.graph_snapshot_id).all()
            adjacency = build_adjacency((e.source_node_id, e.target_node_id) for e in edge_rows)

    # 3) 加载外部告警事件（仅当数据集存在时；不存在则为空，不虚构 event 证据）
    alert_events: list[AlertEvent] = []
    if dsv_id:
        ev_rows = db.query(EventRecord).filter_by(dataset_version_id=dsv_id).all()
        alert_events = [
            AlertEvent(entity_id=r.entity_id, event_time=r.event_time, severity=r.severity)
            for r in ev_rows
            if r.entity_id
        ]

    # 4) 调用纯逻辑：事件组织 + 候选排序
    events = organize_anomaly_events(points)
    candidates = rank_candidates(points, adjacency=adjacency, alert_events=alert_events)

    # 5) 持久化
    for ev in events:
        db.add(
            AnomalyEvent(
                correlation_run_id=run.correlation_run_id,
                event_start=ev.event_start,
                event_end=ev.event_end,
                participant_entities=ev.participant_entities,
                severity=ev.severity,
                time_relation=ev.time_relation,
                source_refs={"detection_run_id": detection_run_id, **(ev.source_refs or {})},
            )
        )
    for c in candidates:
        db.add(
            RootCauseCandidate(
                correlation_run_id=run.correlation_run_id,
                rank=c.rank,
                score=c.score,
                entity_id=c.entity_id,
                evidence=c.evidence,
                uncertainty=c.uncertainty,
            )
        )

    run.finished_at = utcnow()
    run.result_summary = {"events": len(events), "candidates": len(candidates)}
    persist(db)

    return None, {
        "correlation_run_id": run.correlation_run_id,
        "detection_run_id": detection_run_id,
        "dataset_version_id": dsv_id,
        "events": len(events),
        "candidates": len(candidates),
    }


@celery_app.task(name="correlation.run_analysis")
def run_correlation_analysis(task_id: str) -> dict:
    return execute_managed_task(task_id, _correlation_business)
