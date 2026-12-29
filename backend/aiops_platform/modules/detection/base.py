"""统一检测器接口、特征容器与注册表（Part-0.3 §9/§14；Part-2.3 M3）。

设计要点：
- ``BaseDetector``：所有检测器实现同一 ``detect`` 签名，输入 ``FeatureBlock`` + 配置，
  输出 ``list[DetectionResultRow]``；新增检测器只需实现接口并注册，不改任务/路由核心代码。
- ``FeatureBlock``：行 = entity×time 主体网格，列 = metric；缺失值为 ``None``（不默认填 0，
  Part-0.3 §7.5），稠密化（如 IsolationForest）由各检测器按需处理并记录填充策略。
- ``DetectorRegistry``：``detector_key`` → 检测器类；非法 key 抛 ``PlatformError``。
- 检测器版本持久化：``get_or_create_version`` 幂等写入 / 复用 ``Detector`` + ``DetectorVersion``。
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.mysql import insert as mysql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory
from ...core.errors import PlatformError
from ...db.models_detection import Detector, DetectorVersion


def _get_or_create_registration(db: Session, model, identity: dict, values: dict):
    """Let the unique index arbitrate registration without committing caller work.

    The usual, already-registered path is read-only. On a cold-path race an atomic
    insert keeps the transaction usable, and a locking/current read sees the winner
    even when MySQL REPEATABLE READ already established an older snapshot.
    """
    lookup = select(model).filter_by(**identity)
    existing = db.scalar(lookup)
    if existing is not None:
        return existing

    dialect = db.get_bind().dialect.name
    if dialect == "mysql":
        statement = mysql_insert(model).values(**identity, **values)
        primary_key = next(iter(model.__table__.primary_key))
        statement = statement.on_duplicate_key_update(**{primary_key.key: primary_key})
    elif dialect == "sqlite":
        statement = sqlite_insert(model).values(**identity, **values)
        statement = statement.on_conflict_do_nothing(index_elements=list(identity))
    else:
        raise NotImplementedError(f"Detector registration does not support database dialect: {dialect}")
    db.execute(statement)
    return db.scalars(lookup.with_for_update()).one()


@dataclass
class DetectionResultRow:
    """单条检测输出（持久化前的内存表示）。"""

    subject_type: str
    subject_id: str
    start_time: datetime
    end_time: datetime
    raw_score: float | None = None
    anomaly_score: float | None = None
    predicted_label: str = "UNDECIDED"  # NORMAL / ANOMALOUS / UNDECIDED（Part-0.3 §8.1）
    source_refs: dict | None = None
    attributes: dict | None = None


@dataclass
class FeatureBlock:
    """检测特征容器。

    主体网格 = entities × times（entity 主序）：``values[i][j]`` 对应主体 ``subject_at(i)``
    的第 ``j`` 个 metric。缺失值为 ``None``，不得静默填 0（Part-0.3 §7.5）。
    """

    dataset_version_id: str | None
    window_start: datetime | None
    window_end: datetime | None
    entities: list[str]
    times: list[datetime]
    feature_names: list[str]
    values: list[list[float | None]]
    metadata: dict = field(default_factory=dict)

    @property
    def n_subjects(self) -> int:
        return len(self.entities) * len(self.times)

    def subject_index(self, entity: str, time: datetime) -> int:
        return self.entities.index(entity) * len(self.times) + self.times.index(time)

    def subject_at(self, idx: int) -> tuple[str, datetime]:
        n_times = len(self.times)
        return self.entities[idx // n_times], self.times[idx % n_times]


class BaseDetector(ABC):
    """检测器统一接口。子类须定义类属性并实现 ``detect``。"""

    detector_key: str = ""
    version: str = "0.1.0"
    name: str = ""
    description: str = ""
    detector_type: str = "BASELINE"  # STATISTICAL / ML / GRAPH ...
    default_config: dict = {}

    @abstractmethod
    def detect(self, features: FeatureBlock, config: dict | None = None) -> list[DetectionResultRow]:
        """对特征块执行检测，返回每个主体的检测结果。"""

    def get_or_create_version(self, db: Session) -> str:
        """并发复用 Detector / DetectorVersion；事务仍由调用方提交或回滚。"""
        det = _get_or_create_registration(
            db, Detector, {"detector_key": self.detector_key},
            {"name": self.name or self.detector_key, "description": self.description,
             "detector_type": self.detector_type},
        )
        dver = _get_or_create_registration(
            db, DetectorVersion, {"detector_key": self.detector_key, "version": self.version},
            {"detector_id": det.detector_id, "default_config": self.default_config},
        )
        return dver.detector_version_id


class DetectorRegistry:
    """detector_key → 检测器类 的注册表。"""

    def __init__(self) -> None:
        self._registry: dict[str, type[BaseDetector]] = {}

    def register(self, cls: type[BaseDetector]) -> type[BaseDetector]:
        if not getattr(cls, "detector_key", ""):
            raise ValueError("检测器必须定义非空 detector_key")
        self._registry[cls.detector_key] = cls
        return cls

    def get(self, key: str) -> type[BaseDetector]:
        cls = self._registry.get(key)
        if cls is None:
            raise PlatformError(
                "DETECTOR_NOT_FOUND",
                f"未注册的检测器: {key}",
                category=ErrorCategory.VALIDATION_ERROR,
                http_status=400,
            )
        return cls

    def list(self) -> list[dict]:
        return [
            {
                "detector_key": c.detector_key,
                "version": c.version,
                "name": c.name,
                "detector_type": c.detector_type,
                "description": c.description,
                "default_config": c.default_config,
            }
            for c in self._registry.values()
        ]


registry = DetectorRegistry()


def load_detectors() -> None:
    """导入检测器子模块以触发注册（幂等，可重复调用）。"""
    from . import detectors  # noqa: F401
