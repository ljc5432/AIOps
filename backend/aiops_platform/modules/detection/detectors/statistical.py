"""统计基线检测器：基于初始参考窗口的正则化 z-score + 联合判定（纯标准库）。

分数计算：
- 对每个 entity × metric 取前 ``ref_window`` 个非空观测作为参考分布，使用 median + MAD
  抗离群基线（避免窗口内既有尖峰把均值/标准差拉偏后掩盖真实故障）；
- 分母使用 ``max(1.4826*MAD, |median| * relative_std_floor, absolute_std_floor)``，
  避免大基数、零方差指标的微小漂移被放大成巨大分数；
- ``raw_score`` = 各 metric |z| 的最大值；``anomaly_score`` = ``z / (1 + z)``，有界 [0, 1]。

联合判定（抑制单指标单点抖动导致的过检）：
- 强信号：``z >= severe_z_threshold`` 的单点直接判 ANOMALOUS（真实故障可能只持续一个窗口）；
- 中等信号：``z > threshold`` 且多指标投票 >= ``min_metric_votes``，需再连续 ``min_consecutive`` 个
  时间点成立才判 ANOMALOUS，单点毛刺降级为 NORMAL。

注意：参考窗口取自序列最前的 ``ref_window`` 个非空观测，隐含假设数据起始于正常段；
median/MAD 只能抵抗窗口内的少量离群点，若整段起点都处于异常状态仍会漏报。
"""
from __future__ import annotations

import statistics
from datetime import timedelta

from ..base import BaseDetector, DetectionResultRow, FeatureBlock, registry

SUBJECT_TYPE = "ENTITY_TIME_WINDOW"


@registry.register
class StatisticalZScoreDetector(BaseDetector):
    detector_key = "statistical_zscore"
    version = "0.4.0"
    name = "Statistical Z-Score"
    description = (
        "Per-entity per-metric regularized robust z-score (median/MAD baseline) against an "
        "initial reference window; labels require multi-metric corroboration or a severe signal, "
        "and anomaly scores are bounded to [0, 1]."
    )
    detector_type = "STATISTICAL"
    default_config = {
        "ref_window": 5,
        "threshold": 3.0,
        "relative_std_floor": 0.01,
        "absolute_std_floor": 1e-12,
        "min_metric_votes": 2,
        "severe_z_threshold": 6.0,
        "min_consecutive": 2,
    }

    def detect(self, features: FeatureBlock, config: dict | None = None) -> list[DetectionResultRow]:
        cfg = {**self.default_config, **(config or {})}
        ref_window = max(1, int(cfg.get("ref_window", 5)))
        threshold = float(cfg.get("threshold", 3.0))
        relative_std_floor = max(0.0, float(cfg.get("relative_std_floor", 0.01)))
        absolute_std_floor = max(1e-12, float(cfg.get("absolute_std_floor", 1e-12)))
        min_metric_votes = max(1, int(cfg.get("min_metric_votes", 2)))
        severe_z_threshold = max(threshold, float(cfg.get("severe_z_threshold", 6.0)))
        min_consecutive = max(1, int(cfg.get("min_consecutive", 2)))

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
                center = statistics.median(ref)
                mad = statistics.median([abs(x - center) for x in ref])
                scale = max(1.4826 * mad, abs(center) * relative_std_floor, absolute_std_floor)
                ref_stats[m_idx] = (center, scale)

            # 第一遍：逐点计算最大 z 与投票数，区分强信号 / 中等信号候选
            point_scores: list[tuple[float | None, int]] = []
            strong_flags: list[bool] = []
            moderate_flags: list[bool] = []
            for t_idx in range(n_times):
                zs: list[float] = []
                for m_idx, (mean, scale) in ref_stats.items():
                    v = features.values[e_idx * n_times + t_idx][m_idx]
                    if v is None:
                        continue
                    zs.append(abs((v - mean) / scale))
                if not zs:
                    point_scores.append((None, 0))
                    strong_flags.append(False)
                    moderate_flags.append(False)
                    continue
                raw = max(zs)
                votes = sum(1 for z in zs if z > threshold)
                point_scores.append((raw, votes))
                strong_flags.append(raw >= severe_z_threshold)
                moderate_flags.append(raw > threshold and votes >= min_metric_votes)

            # 第二遍：强信号单点直接成立；中等信号需连续 min_consecutive 个时间点
            anomalous_flags = [bool(flag) for flag in strong_flags]
            run_start: int | None = None
            for t_idx in range(n_times + 1):
                is_moderate = t_idx < n_times and moderate_flags[t_idx]
                if is_moderate and run_start is None:
                    run_start = t_idx
                elif not is_moderate and run_start is not None:
                    if t_idx - run_start >= min_consecutive:
                        for k in range(run_start, t_idx):
                            anomalous_flags[k] = True
                    run_start = None

            for t_idx, t in enumerate(features.times):
                raw, votes = point_scores[t_idx]
                if raw is None:
                    score = None
                    label = "UNDECIDED"
                else:
                    score = raw / (1.0 + raw)
                    label = "ANOMALOUS" if anomalous_flags[t_idx] else "NORMAL"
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
                            "aggregation": "max_abs_regularized_zscore",
                            "normalization": "z/(1+z)",
                            "decision": "severe_point or corroborated_moderate_run",
                            "ref_window": ref_window,
                            "threshold": threshold,
                            "relative_std_floor": relative_std_floor,
                            "absolute_std_floor": absolute_std_floor,
                            "min_metric_votes": min_metric_votes,
                            "severe_z_threshold": severe_z_threshold,
                            "min_consecutive": min_consecutive,
                            "metric_votes": votes,
                            "severe": strong_flags[t_idx],
                            "candidate": strong_flags[t_idx] or moderate_flags[t_idx],
                        },
                    )
                )
        return results
