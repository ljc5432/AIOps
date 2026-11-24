"""Stage 3 关联分析数据模型：关联运行 / 异常事件 / 根因候选。

设计遵循 Part-0.3：
- ID 前缀 crun_（关联运行）/ ae_（异常事件）/ rcc_（根因候选）。
- 跨表引用用普通字符串列（不强制外键），与 Stage 1/2 约定一致。
- M4 只读消费 M3/M2 产物，本表仅写入自身产物，不修改检测/数据表。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class CorrelationRun(Base):
    """一次关联分析执行（crun_），与 TaskRun 1:1 关联（task_id），消费一次 DetectionRun。"""

    __tablename__ = "correlation_runs"

    correlation_run_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("crun"))
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    detection_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # events / candidates counts
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class AnomalyEvent(Base):
    """异常事件（ae_）：把时间相邻/重叠的异常检测结果聚合为一个业务事件。"""

    __tablename__ = "anomaly_events"

    anomaly_event_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("ae"))
    correlation_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    event_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    event_end: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    participant_entities: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [ent_...]
    severity: Mapped[str | None] = mapped_column(String(16), nullable=True)  # HIGH / MEDIUM / LOW
    time_relation: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 时间关联关系摘要
    source_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # detection_run_id / result ids
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class CorrelationEvaluation(Base):
    """关联/根因评价结果：由离线评价脚本写入（业务代码不读真值目录）。"""

    __tablename__ = "correlation_evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("ceval"))
    correlation_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    label_source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # top1_hit / top3_hit / root_cause_rank ...
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class RootCauseCandidate(Base):
    """根因候选（rcc_）：一次关联分析产出的排序候选，含可解释证据与不确定性。"""

    __tablename__ = "root_cause_candidates"
    __table_args__ = (
        Index("uq_corr_candidate_rank", "correlation_run_id", "rank", unique=True),
    )

    root_cause_candidate_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("rcc"))
    correlation_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    rank: Mapped[int] = mapped_column(Integer, nullable=False)
    score: Mapped[float] = mapped_column(Float, nullable=False)
    entity_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)  # 内部 entity_id
    evidence: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{type, summary, ref}]
    uncertainty: Mapped[str | None] = mapped_column(Text, nullable=True)
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
