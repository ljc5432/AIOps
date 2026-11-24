"""M6 受控工具集：只读消费 M2/M3/M4 产物与 M5 知识检索，绝不伪造证据。

每个工具返回统一结构：{"tool","available","items","reason"}。
- 数据存在 → available=True，items 含 ref_type/ref_id 可追溯引用；
- 数据缺失（如 core_scenario 无 logs/traces）→ available=False，返回 unavailable 标记，不抛错。

工具为纯函数（接收 db/store/embedder），不依赖 HTTP，便于单测。
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from ...core.metrics import record_knowledge_retrieval
from ...db.models_correlation import AnomalyEvent, CorrelationRun, RootCauseCandidate
from ...db.models_data import EntityMapping, GraphEdge, GraphSnapshot, LogRecord, MetricRecord, SpanRecord
from ...db.models_detection import DetectionResult, DetectionRun
from ..knowledge import Embedder, VectorStore
from ..knowledge.types import SearchHit


def _name_map(db: Session, dataset_version_id: str | None) -> dict[str, str]:
    if not dataset_version_id:
        return {}
    rows = db.query(EntityMapping).filter_by(source_id=dataset_version_id).all()
    return {r.entity_id: r.external_entity_id for r in rows}


def _name_of(name_map: dict[str, str], entity_id: str | None) -> str:
    if not entity_id:
        return ""
    return name_map.get(entity_id, entity_id)


# ---------- 上下文读取（M4 产物） ----------

def get_correlation_context(correlation_run_id: str, db: Session) -> dict:
    """读取一次关联运行的上下文：运行元信息 + 异常事件 + 根因候选 + 实体名映射。"""
    crun = db.get(CorrelationRun, correlation_run_id)
    if crun is None:
        return {"available": False, "reason": f"关联运行不存在: {correlation_run_id}"}
    det_run = db.get(DetectionRun, crun.detection_run_id) if crun.detection_run_id else None
    dsv_id = crun.dataset_version_id or (det_run.dataset_version_id if det_run else None)
    names = _name_map(db, dsv_id)

    events = db.query(AnomalyEvent).filter_by(correlation_run_id=correlation_run_id).all()
    cands = (
        db.query(RootCauseCandidate)
        .filter_by(correlation_run_id=correlation_run_id)
        .order_by(RootCauseCandidate.rank)
        .all()
    )
    return {
        "available": True,
        "correlation_run_id": correlation_run_id,
        "detection_run_id": crun.detection_run_id,
        "dataset_version_id": dsv_id,
        "entity_names": names,
        "events": [
            {
                "anomaly_event_id": e.anomaly_event_id,
                "participant_entities": list(e.participant_entities or []),
                "participant_names": [_name_of(names, x) for x in (e.participant_entities or [])],
                "severity": e.severity,
                "event_start": e.event_start.isoformat() if e.event_start else None,
                "event_end": e.event_end.isoformat() if e.event_end else None,
            }
            for e in events
        ],
        "candidates": [
            {
                "root_cause_candidate_id": c.root_cause_candidate_id,
                "rank": c.rank,
                "score": c.score,
                "entity_id": c.entity_id,
                "entity_name": _name_of(names, c.entity_id),
                "evidence": list(c.evidence or []),
                "uncertainty": c.uncertainty,
            }
            for c in cands
        ],
    }


# ---------- 受控证据工具 ----------

def get_detection_results(correlation_run_id: str, db: Session) -> dict:
    crun = db.get(CorrelationRun, correlation_run_id)
    if crun is None or not crun.detection_run_id:
        return {"tool": "get_detection_results", "available": False, "items": [], "reason": "无关联检测运行"}
    rows = (
        db.query(DetectionResult)
        .filter_by(detection_run_id=crun.detection_run_id)
        .order_by(DetectionResult.anomaly_score.desc())
        .all()
    )
    dsv_id = crun.dataset_version_id
    names = _name_map(db, dsv_id)
    items = [
        {
            "ref_type": "detection_result",
            "ref_id": r.detection_result_id,
            "entity_id": r.subject_id,
            "entity_name": _name_of(names, r.subject_id),
            "anomaly_score": r.anomaly_score,
            "predicted_label": r.predicted_label,
            "start_time": r.start_time.isoformat() if r.start_time else None,
            "end_time": r.end_time.isoformat() if r.end_time else None,
        }
        for r in rows
    ]
    return {"tool": "get_detection_results", "available": bool(items), "items": items, "reason": None if items else "无检测结果"}


def get_metrics(dataset_version_id: str | None, db: Session, limit: int = 50) -> dict:
    if not dataset_version_id:
        return {"tool": "get_metrics", "available": False, "items": [], "reason": "无数据集版本"}
    rows = (
        db.query(MetricRecord)
        .filter_by(dataset_version_id=dataset_version_id)
        .order_by(MetricRecord.event_time.desc())
        .limit(limit)
        .all()
    )
    names = _name_map(db, dataset_version_id)
    items = [
        {
            "ref_type": "metric_record",
            "ref_id": r.record_id,
            "entity_id": r.entity_id,
            "entity_name": _name_of(names, r.entity_id),
            "metric_name": r.metric_name,
            "metric_value": r.metric_value,
            "event_time": r.event_time.isoformat() if r.event_time else None,
        }
        for r in rows
    ]
    return {"tool": "get_metrics", "available": bool(items), "items": items, "reason": None if items else "无指标数据"}


def get_topology(dataset_version_id: str | None, db: Session) -> dict:
    if not dataset_version_id:
        return {"tool": "get_topology", "available": False, "items": [], "reason": "无数据集版本"}
    snap = (
        db.query(GraphSnapshot)
        .filter_by(dataset_version_id=dataset_version_id)
        .order_by(GraphSnapshot.created_at.desc())
        .first()
    )
    if snap is None:
        return {"tool": "get_topology", "available": False, "items": [], "reason": "无拓扑图快照"}
    edges = db.query(GraphEdge).filter_by(graph_snapshot_id=snap.graph_snapshot_id).all()
    names = _name_map(db, dataset_version_id)
    items = [
        {
            "ref_type": "graph_edge",
            "ref_id": f"{snap.graph_snapshot_id}:{e.id}",
            "graph_snapshot_id": snap.graph_snapshot_id,
            "source": _name_of(names, e.source_node_id),
            "target": _name_of(names, e.target_node_id),
            "edge_type": e.edge_type,
        }
        for e in edges
    ]
    return {"tool": "get_topology", "available": True, "items": items, "reason": None}


def search_knowledge(query: str, store: VectorStore, embedder: Embedder, top_k: int = 5) -> dict:
    qvec = embedder.embed([query])[0]
    hits: list[SearchHit] = store.search(qvec, top_k=top_k)
    record_knowledge_retrieval(len(hits))
    items = [
        {
            "ref_type": "knowledge",
            "ref_id": h.doc_id,
            "chunk_index": h.chunk_index,
            "text": h.text,
            "source": h.source,
            "score": h.score,
        }
        for h in hits
    ]
    return {
        "tool": "search_knowledge",
        "available": bool(items),
        "items": items,
        "reason": None if items else "知识库无相关片段",
    }


def get_logs(dataset_version_id: str | None, db: Session, limit: int = 20) -> dict:
    """日志数据缺失时返回 unavailable 标记，绝不伪造日志内容（AC-9）。"""
    if not dataset_version_id:
        return {"tool": "get_logs", "available": False, "items": [], "reason": "无数据集版本"}
    rows = db.query(LogRecord).filter_by(dataset_version_id=dataset_version_id).limit(limit).all()
    if not rows:
        return {
            "tool": "get_logs",
            "available": False,
            "items": [],
            "reason": "当前数据集无日志数据（core_scenario 仅含指标与拓扑）",
        }
    items = [
        {
            "ref_type": "log_record",
            "ref_id": r.record_id,
            "event_time": r.event_time.isoformat() if r.event_time else None,
            "severity": r.severity_text,
            "body": r.body,
        }
        for r in rows
    ]
    return {"tool": "get_logs", "available": True, "items": items, "reason": None}


def get_traces(dataset_version_id: str | None, db: Session, limit: int = 20) -> dict:
    """trace 数据缺失时返回 unavailable 标记，绝不伪造 trace 内容（AC-9）。"""
    if not dataset_version_id:
        return {"tool": "get_traces", "available": False, "items": [], "reason": "无数据集版本"}
    rows = db.query(SpanRecord).filter_by(dataset_version_id=dataset_version_id).limit(limit).all()
    if not rows:
        return {
            "tool": "get_traces",
            "available": False,
            "items": [],
            "reason": "当前数据集无 trace 数据（core_scenario 仅含指标与拓扑）",
        }
    items = [
        {
            "ref_type": "span_record",
            "ref_id": f"span:{r.id}",
            "trace_id": r.trace_id,
            "service_name": r.service_name,
            "operation_name": r.operation_name,
            "duration_ms": r.duration_ms,
        }
        for r in rows
    ]
    return {"tool": "get_traces", "available": True, "items": items, "reason": None}
