"""Stage 4 智能诊断数据模型：诊断运行（报告 + 工具调用记录）。

设计遵循 Part-0.3：
- ID 前缀 diag_（诊断运行），与 TaskRun 1:1 关联（task_id），消费一次 CorrelationRun。
- 跨表引用用普通字符串列（不强制外键），与 Stage 1-4 一致。
- M6 只读消费 M3/M4 产物，本表仅写入自身诊断产物，不修改检测/关联表。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class DiagnosisRun(Base):
    """一次智能诊断执行（diag_），与 TaskRun 1:1 关联，消费一次 CorrelationRun。"""

    __tablename__ = "diagnosis_runs"

    diagnosis_run_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("diag"))
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    correlation_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="RUNNING")  # TaskStatus 取值
    business_result_code: Mapped[str | None] = mapped_column(String(64), nullable=True)
    report: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 结构化诊断报告（AC-7 六类字段）
    tool_calls: Mapped[list] = mapped_column(JSON, nullable=False, default=list)  # [{tool, input, output, ts}]
    error_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
