"""M4 异常事件组织（纯函数，无 DB / Celery 依赖，便于单测）。

将一次检测运行中时间相邻或重叠的异常检测结果聚合为具有业务意义的异常事件。

AC3 约束：事件参与实体的并集必须等于输入 anomalous 的 subject_id 集合
（无遗漏、无凭空新增）。本实现对每个异常点都恰好分配到一个事件簇，
participant_entities 为簇内去重后的 entity_id，因此并集恒等于输入集合。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta


@dataclass
class AnomalyPoint:
    """一条异常检测结果的轻量视图（由 DetectionResult 转换而来）。"""

    entity_id: str
    start_time: datetime
    end_time: datetime
    anomaly_score: float
    source_refs: dict | None = None


@dataclass
class AlertEvent:
    """外部告警事件（来自 EventRecord 等），用于「早期事件」证据。

    仅当数据集真实存在告警事件时才会传入；不存在时 ranker 不会生成 event 证据，
    不会虚构日志/链路证据（AC5）。
    """

    entity_id: str
    event_time: datetime
    severity: str | None = None


@dataclass
class AnomalyEvent:
    """聚合后的异常事件（ae_ 的内存形态，持久化由 tasks/correlation 负责）。"""

    event_start: datetime
    event_end: datetime
    participant_entities: list[str] = field(default_factory=list)
    severity: str = "MEDIUM"  # HIGH / MEDIUM / LOW
    time_relation: dict | None = None
    source_refs: dict | None = None


def _severity_from_score(max_score: float) -> str:
    if max_score >= 0.8:
        return "HIGH"
    if max_score >= 0.5:
        return "MEDIUM"
    return "LOW"


def organize_anomaly_events(points: list[AnomalyPoint], gap_minutes: float = 5.0) -> list[AnomalyEvent]:
    """按时间邻近性把异常点聚合成事件。

    聚类规则：点按 start_time 升序处理；若当前点的 start_time <= 当前簇的最大
    end_time + gap，则并入当前簇（覆盖重叠与相邻窗口），否则开启新簇。
    每个点恰好归入一个簇 → 参与实体并集 == 输入 entity_id 集合（AC3）。
    """
    if not points:
        return []

    ordered = sorted(points, key=lambda p: (p.start_time, p.entity_id))
    gap = timedelta(minutes=gap_minutes)

    clusters: list[list[AnomalyPoint]] = []
    cur: list[AnomalyPoint] = []
    cur_end: datetime | None = None
    for p in ordered:
        if not cur:
            cur = [p]
            cur_end = p.end_time
        elif cur_end is not None and p.start_time <= cur_end + gap:
            cur.append(p)
            if p.end_time > cur_end:
                cur_end = p.end_time
        else:
            clusters.append(cur)
            cur = [p]
            cur_end = p.end_time
    if cur:
        clusters.append(cur)

    events: list[AnomalyEvent] = []
    for cl in clusters:
        start = min(p.start_time for p in cl)
        end = max(p.end_time for p in cl)
        participants: list[str] = []
        for p in cl:
            if p.entity_id not in participants:
                participants.append(p.entity_id)
        max_score = max((p.anomaly_score or 0.0) for p in cl)

        # 时间关联：按最早 onset 排序的参与实体（去重保序）
        onset_sorted = sorted(cl, key=lambda x: (x.start_time, x.entity_id))
        onset_order: list[str] = []
        for p in onset_sorted:
            if p.entity_id not in onset_order:
                onset_order.append(p.entity_id)

        events.append(
            AnomalyEvent(
                event_start=start,
                event_end=end,
                participant_entities=participants,
                severity=_severity_from_score(max_score),
                time_relation={"onset_order": onset_order, "entity_count": len(participants)},
                source_refs={"point_count": len(cl)},
            )
        )
    return events
