"""特征构建：从标准化 MetricRecord 聚合 entity×time 特征向量。

本模块把指标长表按 (entity, 1-min 时间窗) 对齐为主体网格：同一分钟内的多条原始采样取均值，
避免按读取顺序覆盖导致基线随机；缺失值保持 None（不默认填 0，Part-0.3 §7.5）。
需要稠密输入的检测器自行填充并记录策略。
"""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ...db.models_data import MetricRecord
from .base import FeatureBlock


def _floor_minute(dt: datetime) -> datetime:
    """对齐到分钟，消除秒/微秒差异，便于与真值（分钟粒度）连接。"""
    return dt.replace(second=0, microsecond=0)


def build_feature_block(
    db: Session,
    dataset_version_id: str,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
) -> FeatureBlock:
    """查询 dataset_version 的标准化指标，构建 entity×time 特征块。"""
    # Read only the four feature columns; avoid materializing one ORM object per raw sample.
    stmt = select(MetricRecord.entity_id, MetricRecord.event_time, MetricRecord.metric_name,
                  MetricRecord.metric_value).where(MetricRecord.dataset_version_id == dataset_version_id)
    if window_start is not None:
        stmt = stmt.where(MetricRecord.event_time >= window_start)
    if window_end is not None:
        stmt = stmt.where(MetricRecord.event_time <= window_end)
    rows = db.execute(stmt.execution_options(yield_per=1000))

    entity_set: set[str] = set()
    time_set: set[datetime] = set()
    metric_set: set[str] = set()
    value_sums: dict[tuple[str, datetime], dict[str, float]] = {}
    value_counts: dict[tuple[str, datetime], dict[str, int]] = {}

    for r in rows:
        if r.entity_id is None or r.event_time is None or r.metric_name is None:
            continue
        t = _floor_minute(r.event_time)
        key = (r.entity_id, t)
        entity_set.add(r.entity_id)
        time_set.add(t)
        metric_set.add(r.metric_name)
        if r.metric_value is not None:
            sums = value_sums.setdefault(key, {})
            counts = value_counts.setdefault(key, {})
            sums[r.metric_name] = sums.get(r.metric_name, 0.0) + float(r.metric_value)
            counts[r.metric_name] = counts.get(r.metric_name, 0) + 1

    # 同一分钟内多条采样取均值（原始 5s 采样 → 1min 窗口），而非后写覆盖
    value_map: dict[tuple[str, datetime], dict[str, float]] = {
        key: {m: total / value_counts[key][m] for m, total in metrics.items()}
        for key, metrics in value_sums.items()
    }

    entities = sorted(entity_set)
    times = sorted(time_set)
    feature_names = sorted(metric_set)

    # 完整网格 entity × time，保证主体数 = 实体数 × 时间点数（与真值粒度对齐）
    values: list[list[float | None]] = []
    for ent in entities:
        for t in times:
            cell = value_map.get((ent, t), {})
            values.append([cell.get(m) for m in feature_names])

    return FeatureBlock(
        dataset_version_id=dataset_version_id,
        window_start=times[0] if times else window_start,
        window_end=times[-1] if times else window_end,
        entities=entities,
        times=times,
        feature_names=feature_names,
        values=values,
        metadata={
            "feature_names": feature_names,
            "n_entities": len(entities),
            "n_times": len(times),
            "time_aggregation": "mean of raw samples within each 1-min window",
            "missing_policy": "missing kept as None (never zero-filled); "
            "dense-input detectors impute per-entity mean and record the strategy",
        },
    )
