"""Stage 2 检测引擎数据模型：检测器 / 检测器版本 / 检测运行 / 检测结果 / 评价。

设计遵循 Part-0.3：
- ID 前缀 det_（检测器）/ dver_（检测器版本）/ drun_（检测运行）/ dres_（检测结果）/ deval_（评价）。
- DetectionResult 字段对齐 §9.1：detection_run_id / subject_type / subject_id / start_time /
  end_time / raw_score / anomaly_score / predicted_label / detector_version_id + 来源引用。
- 图快照/节点关联列可空：非图检测器留空，图检测器（后续阶段）填入。
- 沿用 Stage 1 约定：跨表引用用普通字符串列（不强制外键），避免建表顺序与迁移耦合。
"""
from datetime import datetime

from sqlalchemy import JSON, DateTime, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from ..core.ids import new_id
from ..core.time import utcnow
from .base import Base


def _id(prefix: str):
    return lambda: new_id(prefix)


class Detector(Base):
    """检测器定义（能力元信息）。"""

    __tablename__ = "detectors"

    detector_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("det"))
    detector_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    detector_type: Mapped[str | None] = mapped_column(String(32), nullable=True)  # STATISTICAL / ML / GRAPH ...
    is_active: Mapped[bool] = mapped_column(default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DetectorVersion(Base):
    """检测器版本：配置 + 代码版本可追溯。同一 (detector_key, version) 唯一。"""

    __tablename__ = "detector_versions"
    __table_args__ = (
        Index("uq_detector_version", "detector_key", "version", unique=True),
    )

    detector_version_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("dver"))
    detector_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    detector_key: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    version: Mapped[str] = mapped_column(String(32), nullable=False)
    code_version: Mapped[str | None] = mapped_column(String(64), nullable=True)
    default_config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DetectionRun(Base):
    """一次检测执行（drun_），与 TaskRun 1:1 关联（task_id）。"""

    __tablename__ = "detection_runs"

    detection_run_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("drun"))
    task_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    dataset_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    detector_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    detector_key: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    config: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    window_start: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    window_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    result_summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # total / anomalous counts
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DetectionResult(Base):
    """一条检测输出（dres_），对齐 Part-0.3 §9.1。"""

    __tablename__ = "detection_results"

    detection_result_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("dres"))
    detection_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    detector_version_id: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    subject_type: Mapped[str] = mapped_column(String(32), nullable=False)  # ENTITY_TIME_WINDOW / ...
    subject_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)  # 内部 entity_id
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    anomaly_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    predicted_label: Mapped[str | None] = mapped_column(String(16), nullable=True, index=True)  # NORMAL/ANOMALOUS/UNDECIDED
    # 图检测器关联（非图检测器留空，Part-0.3 §9.1）
    graph_snapshot_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    graph_node_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_refs: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # 输入数据版本/特征 schema 引用
    attributes: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


class DetectionEvaluation(Base):
    """检测评价结果：由测试/离线脚本写入（业务代码不读真值目录）。"""

    __tablename__ = "detection_evaluations"

    evaluation_id: Mapped[str] = mapped_column(String(64), primary_key=True, default=_id("deval"))
    detection_run_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    match_grain: Mapped[str | None] = mapped_column(String(32), nullable=True)  # ENTITY_TIME_WINDOW
    label_source: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metrics: Mapped[dict | None] = mapped_column(JSON, nullable=True)  # precision/recall/f1/auc_roc/auc_pr
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
