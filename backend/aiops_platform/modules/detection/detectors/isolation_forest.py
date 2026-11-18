"""IsolationForest 基线检测器（传统机器学习，依赖 scikit-learn）。

按实体独立拟合：每个实体仅使用自身出现过的 metric 列（避免跨实体指标集不一致），
缺失值按该实体该 metric 的均值填充并记录策略（Part-0.3 §7.5 不静默填 0）。
与统计基线共享相同 FeatureBlock 输入与 DetectionResultRow 输出协议，便于对比。
"""
from __future__ import annotations

from datetime import timedelta

import numpy as np
from sklearn.ensemble import IsolationForest

from ..base import BaseDetector, DetectionResultRow, FeatureBlock, registry

SUBJECT_TYPE = "ENTITY_TIME_WINDOW"


@registry.register
class IsolationForestDetector(BaseDetector):
    detector_key = "isolation_forest"
    version = "0.1.0"
    name = "Isolation Forest"
    description = (
        "Per-entity IsolationForest on its own observed metrics; "
        "missing values imputed with per-entity per-metric mean."
    )
    detector_type = "ML"
    default_config = {"n_estimators": 100, "random_state": 42, "contamination": "auto"}

    def detect(self, features: FeatureBlock, config: dict | None = None) -> list[DetectionResultRow]:
        cfg = {**self.default_config, **(config or {})}
        n_times = len(features.times)
        n_metrics = len(features.feature_names)
        results: list[DetectionResultRow] = []
        imputation_log: dict[str, str] = {}

        for e_idx, entity in enumerate(features.entities):
            present = [
                m
                for m in range(n_metrics)
                if any(features.values[e_idx * n_times + t][m] is not None for t in range(n_times))
            ]
            if not present or n_times < 2:
                for t_idx, t in enumerate(features.times):
                    results.append(
                        DetectionResultRow(
                            subject_type=SUBJECT_TYPE,
                            subject_id=entity,
                            start_time=t,
                            end_time=t + timedelta(minutes=1),
                            predicted_label="UNDECIDED",
                        )
                    )
                continue

            x = np.full((n_times, len(present)), np.nan, dtype=float)
            for j, m in enumerate(present):
                col = [features.values[e_idx * n_times + t][m] for t in range(n_times)]
                x[:, j] = col
                valid = x[~np.isnan(x[:, j]), j]
                # present 仅含至少一个非空值的 metric，故 valid 恒非空；断言显式化该不变量，
                # 避免字面量 0.0 被误读为"缺失时静默填 0"（违反 §7.5）。
                assert valid.size > 0, (
                    f"metric {features.feature_names[m]} of entity {entity} has no valid values"
                )
                fill = float(valid.mean())
                x[np.isnan(x[:, j]), j] = fill
                imputation_log[f"{entity}:{features.feature_names[m]}"] = "mean"

            clf = IsolationForest(
                n_estimators=int(cfg.get("n_estimators", 100)),
                random_state=cfg.get("random_state", 42),
                contamination=cfg.get("contamination", "auto"),
            )
            clf.fit(x)
            preds = clf.predict(x)  # -1 anomaly / 1 normal
            scores = clf.score_samples(x)  # lower = more anomalous

            for t_idx, t in enumerate(features.times):
                anom_score = float(-scores[t_idx])  # higher = more anomalous
                label = "ANOMALOUS" if int(preds[t_idx]) == -1 else "NORMAL"
                results.append(
                    DetectionResultRow(
                        subject_type=SUBJECT_TYPE,
                        subject_id=entity,
                        start_time=t,
                        end_time=t + timedelta(minutes=1),
                        raw_score=float(scores[t_idx]),
                        anomaly_score=anom_score,
                        predicted_label=label,
                        source_refs={
                            "imputation": "per_entity_per_metric_mean",
                            "metrics_used": [features.feature_names[m] for m in present],
                        },
                    )
                )
        return results
