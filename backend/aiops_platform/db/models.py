"""Stage 0 数据模型：TaskRun / TaskEvent，见 0.4 §4。"""
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.mysql import DATETIME
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ..core.time import utcnow
from .base import Base

TASK_TIME = DateTime(timezone=True).with_variant(DATETIME(fsp=6), "mysql")


class TaskRun(Base):
    __tablename__ = "task_runs"
    __table_args__ = (
        Index("ix_task_owner_status", "owner_username", "status"),
        Index("ix_task_type_status", "task_type", "status"),
        Index("ix_task_status_lease", "status", "lease_expires_at"),
        Index("ix_task_created_id", "created_at", "task_id"),
    )

    task_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    task_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    owner_username: Mapped[str | None] = mapped_column(String(64), nullable=True)
    admission_reserved: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    lease_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    lease_expires_at: Mapped[datetime | None] = mapped_column(TASK_TIME, nullable=True)
    attempt_started_at: Mapped[datetime | None] = mapped_column(TASK_TIME, nullable=True)
    business_result_code: Mapped[str | None] = mapped_column(String(64), nullable=True)

    parent_task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workflow_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    workflow_step_run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    analysis_case_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True)

    input_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    output_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    current_stage: Mapped[str | None] = mapped_column(String(128), nullable=True)
    warning_count: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)

    config_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    code_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)

    created_at: Mapped[datetime] = mapped_column(TASK_TIME, default=utcnow, nullable=False)
    queued_at: Mapped[datetime] = mapped_column(TASK_TIME, nullable=True)
    started_at: Mapped[datetime] = mapped_column(TASK_TIME, nullable=True)
    finished_at: Mapped[datetime] = mapped_column(TASK_TIME, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(TASK_TIME, default=utcnow, onupdate=utcnow, nullable=False)

    events: Mapped[list["TaskEvent"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="TaskEvent.occurred_at"
    )


class TaskEvent(Base):
    __tablename__ = "task_events"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    task_id: Mapped[str] = mapped_column(String(64), ForeignKey("task_runs.task_id"), nullable=False, index=True)
    attempt: Mapped[int] = mapped_column(Integer, default=1)
    from_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    to_status: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    occurred_at: Mapped[datetime] = mapped_column(TASK_TIME, default=utcnow, nullable=False)

    task: Mapped["TaskRun"] = relationship(back_populates="events")


class Submission(Base):
    """Only hashes of caller keys are retained; scope includes authenticated owner."""
    __tablename__ = "task_submissions"

    submission_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    resource_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(TASK_TIME, default=utcnow, nullable=False)


class AdmissionCounter(Base):
    __tablename__ = "task_admission_counters"

    scope: Mapped[str] = mapped_column(String(160), primary_key=True)
    active: Mapped[int] = mapped_column(Integer, default=0, nullable=False)


class TaskOutbox(Base):
    __tablename__ = "task_outbox"
    __table_args__ = (Index("ix_outbox_available", "available_at"),)

    task_id: Mapped[str] = mapped_column(ForeignKey("task_runs.task_id"), primary_key=True)
    available_at: Mapped[datetime] = mapped_column(TASK_TIME, default=utcnow, nullable=False)
    claim_token: Mapped[str | None] = mapped_column(String(64), nullable=True)
    claim_expires_at: Mapped[datetime | None] = mapped_column(TASK_TIME, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(TASK_TIME, nullable=True)
    publish_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    last_error: Mapped[str | None] = mapped_column(String(255), nullable=True)
