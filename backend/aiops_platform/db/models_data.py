"""Stage 1 标准化数据模型：数据集/批次/质量/实体/遥测/拓扑/图快照/真值标签。

设计遵循 Part-0.3：snake_case 字段、UTC 时间、ID 前缀、来源可追溯、原始/标准化分层。
GroundTruthLabel 与特征表物理隔离（无外键），避免标签泄漏到特征。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class DatasetVersion(Base):
    __tablename__ = "dataset_versions"

    dataset_version_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("dsv"))
    dataset_name: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    content_hash: Mapped[str | None] = mapped_column(String(128), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class IngestionBatch(Base):
    __tablename__ = "ingestion_batches"

    batch_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("ing"))
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    file_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    format: Mapped[str | None] = mapped_column(String(32), nullable=True)
    record_count: Mapped[int] = mapped_column(Integer, default=0)
    quality_status: Mapped[str | None] = mapped_column(String(32), nullable=True)  # OK / PARTIAL / BLOCKED
    quality_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class QualityIssue(Base):
    __tablename__ = "quality_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    issue_code: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    severity: Mapped[str | None] = mapped_column(String(16), nullable=True)
    row_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    message: Mapped[str | None] = mapped_column(String(512), nullable=True)
    details: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class Entity(Base):
    __tablename__ = "entities"

    entity_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("ent"))
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    entity_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    environment: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    host_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict | None] = mapped_column("metadata", JSON, nullable=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class EntityMapping(Base):
    __tablename__ = "entity_mappings"
    __table_args__ = (
        Index("uq_entity_mapping_source_external", "source_id", "external_entity_id", unique=True),
    )

    mapping_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("emap"))
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_id: Mapped[str] = mapped_column(String(128), nullable=False)
    source_namespace: Mapped[str | None] = mapped_column(String(128), nullable=True)
    external_entity_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    external_entity_id: Mapped[str] = mapped_column(String(255), nullable=False)


class MetricRecord(Base):
    __tablename__ = "metric_records"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("mrec"))
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    metric_name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    metric_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    metric_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    metric_unit: Mapped[str | None] = mapped_column(String(64), nullable=True)
    instance_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class LogRecord(Base):
    __tablename__ = "log_records"

    record_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("log"))
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    severity_text: Mapped[str | None] = mapped_column(String(32), nullable=True)
    body: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    span_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)


class SpanRecord(Base):
    __tablename__ = "span_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    trace_id: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    span_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    parent_span_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    service_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    operation_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    start_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    end_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[float | None] = mapped_column(Float, nullable=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class EventRecord(Base):
    __tablename__ = "event_records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    event_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    event_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    severity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class TopologyRelation(Base):
    __tablename__ = "topology_relations"

    relation_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("rel"))
    source_entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    target_entity_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    relation_type: Mapped[str] = mapped_column(String(32), nullable=False)
    direction: Mapped[str | None] = mapped_column(String(16), nullable=True)
    source_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    valid_from: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    valid_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)


class GraphSnapshot(Base):
    __tablename__ = "graph_snapshots"

    graph_snapshot_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("gsp"))
    graph_type: Mapped[str] = mapped_column(String(32), nullable=False)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    node_count: Mapped[int] = mapped_column(Integer, default=0)
    edge_count: Mapped[int] = mapped_column(Integer, default=0)
    builder_version: Mapped[str | None] = mapped_column(String(32), nullable=True)
    directed: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class GraphNode(Base):
    __tablename__ = "graph_nodes"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    graph_snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    node_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class GraphEdge(Base):
    __tablename__ = "graph_edges"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    graph_snapshot_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    source_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    target_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    edge_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    relation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)


class GroundTruthLabel(Base):
    """真值标签表：与特征表物理隔离，无外键耦合（Part-0.3 §8.4）。"""

    __tablename__ = "ground_truth_labels"

    label_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("gtl"))
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    entity_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    label_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    label_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    event_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_id: Mapped[str | None] = mapped_column(String(128), nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
