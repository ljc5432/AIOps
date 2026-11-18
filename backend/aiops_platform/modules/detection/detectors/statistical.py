"""统计基线检测器：基于初始参考窗口的 z-score（纯标准库，不依赖 sklearn）。

对每个 entity × metric，取前 ``ref_window`` 个非空观测作为参考分布（core_scenario 前 5 分钟为正常），
计算各时刻 z = (value - ref_mean) / (ref_std + eps)；主体异常分 = 各 metric |z| 的最大值，
超过 threshold 判为 ANOMALOUS。全序列 z-score 在异常点占多数时会失效，故用参考窗口基线。

注意：参考窗口取自序列最前的 ``ref_window`` 个非空观测，隐含假设数据起始于正常段；
若数据起点落在异常窗口内，参考均值/方差会被污染，导致漏报。生产使用时应保证前置正常
窗口（core_scenario 前 5 分钟为正常，故无影响）。
"""
from __future__ import annotations

import math
from datetime import timedelta

from ..base import BaseDetector, DetectionResultRow, FeatureBlock, registry

SUBJECT_TYPE = "ENTITY_TIME_WINDOW"


@registry.register
class StatisticalZScoreDetector(BaseDetector):
    detector_key = "statistical_zscore"
    version = "0.1.0"
    name = "Statistical Z-Score"
    description = (
        "Per-entity per-metric z-score against an initial reference window; "
        "a subject is anomalous if its max |z| exceeds the threshold."
    )
    detector_type = "STATISTICAL"
    default_config = {"ref_window": 5, "threshold": 3.0}

    def detect(self, features: FeatureBlock, config: dict | None = None) -> list[DetectionResultRow]:
        cfg = {**self.default_config, **(config or {})}
        ref_window = max(1, int(cfg.get("ref_window", 5)))
        threshold = float(cfg.get("threshold", 3.0))

        n_times = len(features.times)
        n_metrics = len(features.feature_names)
        results: list[DetectionResultRow] = []

        for e_idx, entity in enumerate(features.entities):
            # 每个 metric 的参考统计量（前 ref_window 个非空值）
            ref_stats: dict[int, tuple[float, float]] = {}
            for m_idx in range(n_metrics):
                vals = [
                    features.values[e_idx * n_times + t_idx][m_idx]
                    for t_idx in range(n_times)
                    if features.values[e_idx * n_times + t_idx][m_idx] is not None
                ]
                if not vals:
                    continue
                ref = vals[:ref_window]
                mean = sum(ref) / len(ref)
                var = sum((x - mean) ** 2 for x in ref) / len(ref)
                ref_stats[m_idx] = (mean, math.sqrt(var))

            for t_idx, t in enumerate(features.times):
                zs: list[float] = []
                for m_idx, (mean, std) in ref_stats.items():
                    v = features.values[e_idx * n_times + t_idx][m_idx]
                    if v is None:
                        continue
                    zs.append(abs((v - mean) / (std + 1e-9)))
                if zs:
                    score = max(zs)
                    label = "ANOMALOUS" if score > threshold else "NORMAL"
                    raw = score
                else:
                    score = None
                    label = "UNDECIDED"
                    raw = None
                results.append(
                    DetectionResultRow(
                        subject_type=SUBJECT_TYPE,
                        subject_id=entity,
                        start_time=t,
                        end_time=t + timedelta(minutes=1),
                        raw_score=raw,
                        anomaly_score=score,
                        predicted_label=label,
                        source_refs={
                            "aggregation": "max_abs_zscore",
                            "ref_window": ref_window,
                            "threshold": threshold,
                        },
                    )
                )
        return results
