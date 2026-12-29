"""标准化写入：把异构记录转为 Part-0.3 规范表并入库。

metrics 路径统一：布局识别（宽→长熔化）→ 质量检查 → 实体解析 → 写入。
logs/spans/events/topology 走轻量映射 + 实体解析（无强制质量阻断）。
"""
from datetime import datetime

from sqlalchemy.orm import Session
from sqlalchemy import insert

from ...core.enums import MetricType
from ...core.ids import new_time_ordered_id
from ...db.models_data import (
    EventRecord,
    GroundTruthLabel,
    LogRecord,
    MetricRecord,
    QualityIssue,
    SpanRecord,
    TopologyRelation,
)
from .entity_resolver import EntityResolver
from .field_mapping import map_fields
from .layout import is_wide_metrics, melt_wide_metrics
from .quality import run_quality_checks
from .time_parser import parse_ts


def _to_float(value):
    if value in (None, ""):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _map_long_records(raw_records: list[dict]) -> list[dict]:
    out = []
    for r in raw_records:
        canon, attrs = map_fields(r)
        canon["attributes"] = attrs
        out.append(canon)
    return out


def _write_quality_issues(db: Session, batch_id: str, issues: list[dict]) -> None:
    for issue in issues:
        db.add(QualityIssue(
            batch_id=batch_id,
            issue_code=issue["issue_code"],
            severity=issue.get("severity"),
            row_number=issue.get("row_number"),
            message=issue.get("message"),
            details=issue.get("details"),
        ))


def ingest_metrics(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    batch_id: str,
    raw_records: list[dict],
    *, seen: set[str] | None = None, row_offset: int = 0,
) -> dict:
    """metrics 核心路径：布局识别 → 质量检查 → 写入。返回 {count, disposition, quality}。"""
    if is_wide_metrics(raw_records):
        canonical = melt_wide_metrics(raw_records)
        for rec in canonical:
            rec.setdefault("attributes", {})
    else:
        canonical = _map_long_records(raw_records)

    quality = run_quality_checks(canonical, seen=seen, row_offset=row_offset)
    _write_quality_issues(db, batch_id, quality["issues"])

    count = 0
    pending = []
    for rec in quality["valid_records"]:
        ent_id = resolver.resolve(rec.get("entity_id"), rec.get("entity_type"))
        attrs = dict(rec.get("attributes") or {})
        if rec.get("event_time_raw") is not None:
            attrs.setdefault("source_timestamp_raw", str(rec["event_time_raw"]))
        pending.append(dict(
            record_id=new_time_ordered_id("mrec"),
            dataset_version_id=dataset_version_id,
            batch_id=batch_id,
            event_time=rec["event_time"],
            entity_id=ent_id,
            metric_name=str(rec.get("metric_name", "")),
            metric_type=MetricType.GAUGE.value,
            metric_value=_to_float(rec.get("metric_value")),
            metric_unit=rec.get("metric_unit") or None,
            instance_id=rec.get("instance_id") or None,
            attributes=attrs or None,
            source_id=resolver.source_id,
        ))
        count += 1
        if len(pending) >= 1000:
            db.execute(insert(MetricRecord), pending)
            pending.clear()
    if pending:
        db.execute(insert(MetricRecord), pending)
    db.flush()
    return {"count": count, "disposition": quality["disposition"], "quality": quality}


def ingest_logs(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    batch_id: str,
    raw_records: list[dict],
) -> int:
    count = 0
    for r in raw_records:
        canon, attrs = map_fields(r)
        raw_ts = canon.get("event_time_raw")
        if raw_ts is None:
            continue
        try:
            event_time = parse_ts(raw_ts)
        except ValueError:
            continue
        ent_id = resolver.resolve(canon.get("entity_id"))
        attrs = dict(attrs)
        attrs.setdefault("source_timestamp_raw", str(raw_ts))
        db.add(LogRecord(
            dataset_version_id=dataset_version_id,
            batch_id=batch_id,
            event_time=event_time,
            severity_text=canon.get("severity_text"),
            body=canon.get("body"),
            entity_id=ent_id,
            trace_id=canon.get("trace_id"),
            span_id=canon.get("span_id"),
            attributes=attrs or None,
            source_id=resolver.source_id,
        ))
        count += 1
    db.flush()
    return count


def ingest_spans(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    batch_id: str,
    raw_records: list[dict],
) -> int:
    count = 0
    for r in raw_records:
        canon, attrs = map_fields(r)
        # 起始时间：优先 start_time_ms（epoch），其次 start_time_raw（ISO）
        start_time = None
        if canon.get("start_time_ms") is not None:
            try:
                start_time = parse_ts(canon["start_time_ms"])
            except ValueError:
                start_time = None
        if start_time is None and canon.get("start_time_raw") is not None:
            try:
                start_time = parse_ts(canon["start_time_raw"])
            except ValueError:
                start_time = None
        end_time = None
        if canon.get("end_time_raw") is not None:
            try:
                end_time = parse_ts(canon["end_time_raw"])
            except ValueError:
                end_time = None
        duration_ms = _to_float(canon.get("duration_ms"))
        if end_time is None and start_time is not None and duration_ms is not None:
            from datetime import timedelta
            end_time = start_time + timedelta(milliseconds=duration_ms)
        ent_id = resolver.resolve(canon.get("entity_id"))
        db.add(SpanRecord(
            trace_id=canon.get("trace_id"),
            span_id=canon.get("span_id"),
            parent_span_id=canon.get("parent_span_id"),
            entity_id=ent_id,
            service_name=canon.get("entity_id"),
            operation_name=canon.get("operation_name"),
            start_time=start_time,
            end_time=end_time,
            duration_ms=duration_ms,
            status=canon.get("status") or attrs.get("status_code"),
            attributes=attrs or None,
            source_id=resolver.source_id,
            dataset_version_id=dataset_version_id,
        ))
        count += 1
    db.flush()
    return count


def ingest_events(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    batch_id: str,
    raw_records: list[dict],
) -> int:
    count = 0
    for r in raw_records:
        canon, attrs = map_fields(r)
        raw_ts = canon.get("event_time_raw")
        if raw_ts is None:
            continue
        try:
            event_time = parse_ts(raw_ts)
        except ValueError:
            continue
        ent_id = resolver.resolve(canon.get("entity_id"))
        db.add(EventRecord(
            event_id=canon.get("event_id"),
            event_type=str(canon.get("event_type", "EVENT")),
            event_time=event_time,
            entity_id=ent_id,
            severity=canon.get("severity"),
            description=canon.get("description"),
            attributes=attrs or None,
            source_id=resolver.source_id,
            dataset_version_id=dataset_version_id,
        ))
        count += 1
    db.flush()
    return count


def ingest_inventory(db: Session, resolver: EntityResolver, entities: list[dict]) -> int:
    """从 service_inventory 预注册实体（幂等）。"""
    count = 0
    for ent in entities:
        resolver.register(
            external_id=ent.get("entity_id"),
            entity_type=ent.get("entity_type"),
            entity_name=ent.get("display_name"),
            instance_id=ent.get("instance_id"),
            host_id=ent.get("host_id"),
            attrs={"team": ent.get("team")} if ent.get("team") else None,
        )
        count += 1
    db.flush()
    return count


def ingest_topology(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    edges: list[dict],
) -> int:
    count = 0
    for edge in edges:
        src = resolver.resolve(edge.get("source"))
        tgt = resolver.resolve(edge.get("target"))
        if not src or not tgt:
            continue
        db.add(TopologyRelation(
            source_entity_id=src,
            target_entity_id=tgt,
            relation_type=str(edge.get("relation", "DEPENDS_ON")),
            direction="directed",
            dataset_version_id=dataset_version_id,
        ))
        count += 1
    db.flush()
    return count


def write_ground_truth(
    db: Session,
    resolver: EntityResolver,
    dataset_version_id: str,
    labels: list[dict],
) -> int:
    """写真值标签（与特征表物理隔离，无外键）。"""
    count = 0
    for label in labels:
        ent_id = None
        ext = label.get("entity_id") or label.get("root_cause_service")
        if ext:
            ent_id = resolver.resolve(ext)
        event_time = None
        if label.get("event_time") is not None or label.get("inject_time") is not None:
            try:
                event_time = parse_ts(label.get("event_time") or label.get("inject_time"))
            except ValueError:
                event_time = None
        db.add(GroundTruthLabel(
            dataset_version_id=dataset_version_id,
            entity_id=ent_id,
            label_type=str(label.get("label_type", "ANOMALY")),
            label_value=str(label.get("label_value") or label.get("value") or ""),
            event_time=event_time,
            source_id=resolver.source_id,
            attributes={k: v for k, v in label.items() if k not in ("label_type", "label_value", "value", "entity_id", "root_cause_service", "event_time", "inject_time")},
        ))
        count += 1
    db.flush()
    return count
