"""检测评价指标（纯函数，无文件 IO、不读取真值目录）。

调用方负责：
1. 把检测结果的内部 ``ent_`` 经 EntityMapping 对齐到真值外部 entity_id；
2. 读取真值 CSV 并传入本函数（仅测试 / 离线评价脚本可读真值目录，业务代码不读）。

匹配粒度：(timestamp, entity_id)，与检测真值表一致（Part-0.3 §14）。
"""
from __future__ import annotations

from datetime import datetime


def _truth_positive(g: dict) -> bool:
    if g.get("anomaly_label") == "ANOMALOUS":
        return True
    if g.get("is_anomalous") is True:
        return True
    return False


def compute_metrics(predicted_rows: list[dict], ground_truth_rows: list[dict]) -> dict:
    """计算 Precision/Recall/F1/AUC-ROC/AUC-PR。

    predicted_rows 元素：{timestamp, entity_id, predicted_label, anomaly_score}
    ground_truth_rows 元素：{timestamp, entity_id, anomaly_label|is_anomalous}
    """
    gt_index: dict[tuple[datetime, str], dict] = {
        (r["timestamp"], r["entity_id"]): r for r in ground_truth_rows
    }

    y_true: list[int] = []
    y_pred: list[int] = []
    y_score: list[float] = []
    matched = 0

    for p in predicted_rows:
        g = gt_index.get((p["timestamp"], p["entity_id"]))
        if g is None:
            continue
        matched += 1
        y_true.append(1 if _truth_positive(g) else 0)
        y_pred.append(1 if p.get("predicted_label") == "ANOMALOUS" else 0)
        if p.get("anomaly_score") is not None:
            y_score.append(float(p["anomaly_score"]))

    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)

    precision = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    recall = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) > 0 else 0.0

    auc_roc: float | None = None
    auc_pr: float | None = None
    if len(y_score) == len(y_true) and len(y_true) > 1 and len(set(y_true)) > 1:
        try:
            from sklearn.metrics import average_precision_score, roc_auc_score

            auc_roc = float(roc_auc_score(y_true, y_score))
            auc_pr = float(average_precision_score(y_true, y_score))
        except Exception:
            auc_roc = None
            auc_pr = None

    return {
        "matched": matched,
        "n_predicted": len(predicted_rows),
        "n_ground_truth": len(ground_truth_rows),
        # 实际参与 AUC 计算的有分样本数；若 < matched 说明部分行 anomaly_score 为 None，
        # AUC 因长度不等会返回 None（可据此判断评价是否部分缺失，提升可观测性）。
        "n_scored": len(y_score),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "auc_roc": auc_roc,
        "auc_pr": auc_pr,
    }
