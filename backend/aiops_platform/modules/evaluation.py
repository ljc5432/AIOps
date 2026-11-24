"""离线评价编排：把检测/关联产物与真值对齐后写入评价表。

边界（test assets README + Part-0.3）：
- 本模块不做文件 IO、不读取 truth 目录；调用方（``scripts/evaluate_runs.py`` 或测试）负责读取真值。
- 评价单独落表，不回写检测结果，避免标签污染特征。
- 匹配粒度与检测真值表一致：``(timestamp, entity_id)``，时间对齐到分钟。
"""
from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from ..db.models_correlation import CorrelationEvaluation, CorrelationRun, RootCauseCandidate
from ..db.models_data import EntityMapping
from ..db.models_detection import DetectionEvaluation, DetectionResult, DetectionRun
from .detection.evaluation import compute_metrics


def normalize_ts(value: datetime | str) -> datetime:
    """对齐到分钟并统一为 naive UTC，消除 MySQL/SQLite 回读 tz 差异。"""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return value.replace(second=0, microsecond=0)


def _entity_name_map(db: Session, dataset_version_id: str | None) -> dict[str, str]:
    """内部 ent_ → 外部实体名（按 dataset_version_id 作用域）。"""
    if not dataset_version_id:
        return {}
    rows = db.query(EntityMapping).filter_by(source_id=dataset_version_id).all()
    return {r.entity_id: r.external_entity_id for r in rows}


def _upsert(db: Session, model, filter_by: dict, values: dict):
    obj = db.query(model).filter_by(**filter_by).order_by(model.created_at.desc()).first()
    if obj is None:
        obj = model(**filter_by, **values)
        db.add(obj)
    else:
        for key, val in values.items():
            setattr(obj, key, val)
    db.flush()
    return obj


def evaluate_detection_run(
    db: Session,
    detection_run_id: str,
    ground_truth_rows: list[dict],
    label_source: str | None = None,
) -> DetectionEvaluation:
    """计算并落库单个检测运行的 P/R/F1/AUC。

    ground_truth_rows 元素：``{timestamp, entity_id, anomaly_label|is_anomalous}``（外部实体名）。
    """
    run = db.get(DetectionRun, detection_run_id)
    if run is None:
        raise ValueError(f"detection_run 不存在: {detection_run_id}")

    name_map = _entity_name_map(db, run.dataset_version_id)
    results = db.query(DetectionResult).filter_by(detection_run_id=detection_run_id).all()

    predicted: list[dict] = []
    unmapped = 0
    for r in results:
        external = name_map.get(r.subject_id)
        if external is None:
            unmapped += 1
            continue
        predicted.append(
            {
                "timestamp": normalize_ts(r.start_time),
                "entity_id": external,
                "predicted_label": r.predicted_label,
                "anomaly_score": r.anomaly_score,
            }
        )

    truth = [
        {
            "timestamp": normalize_ts(g["timestamp"]),
            "entity_id": g["entity_id"],
            "anomaly_label": g.get("anomaly_label"),
            "is_anomalous": g.get("is_anomalous"),
        }
        for g in ground_truth_rows
    ]
    metrics = compute_metrics(predicted, truth)
    metrics.update(
        {
            "n_results": len(results),
            "n_unmapped": unmapped,
            "detector_key": run.detector_key,
            "match_grain": "ENTITY_TIME_WINDOW",
        }
    )
    return _upsert(
        db,
        DetectionEvaluation,
        {"detection_run_id": detection_run_id, "label_source": label_source},
        {"match_grain": "ENTITY_TIME_WINDOW", "metrics": metrics},
    )


def evaluate_correlation_run(
    db: Session,
    correlation_run_id: str,
    *,
    expected_root_cause: str,
    expected_impacted: list[str] | None = None,
    expected_path: list[str] | None = None,
    label_source: str | None = None,
) -> CorrelationEvaluation:
    """计算并落库单个关联运行的根因 Top-k 命中与影响面覆盖。

    候选实体经 EntityMapping 还原为外部实体名后与真值比对；未映射的候选计入
    ``n_unmapped``（不当作命中，避免因 ID 体系差异虚增准确率）。
    """
    run = db.get(CorrelationRun, correlation_run_id)
    if run is None:
        raise ValueError(f"correlation_run 不存在: {correlation_run_id}")

    name_map = _entity_name_map(db, run.dataset_version_id)
    candidates = (
        db.query(RootCauseCandidate)
        .filter_by(correlation_run_id=correlation_run_id)
        .order_by(RootCauseCandidate.rank)
        .all()
    )

    ranked: list[str] = []
    unmapped = 0
    for c in candidates:
        external = name_map.get(c.entity_id)
        if external is None:
            unmapped += 1
            continue
        ranked.append(external)

    rank_of_truth = ranked.index(expected_root_cause) + 1 if expected_root_cause in ranked else None
    impacted = set(expected_impacted or [])
    path = set(expected_path or [])

    metrics = {
        "expected_root_cause": expected_root_cause,
        "predicted_top1": ranked[0] if ranked else None,
        "predicted_top1_score": candidates[0].score if candidates else None,
        "candidate_count": len(candidates),
        "n_unmapped": unmapped,
        "root_cause_rank": rank_of_truth,
        "top1_hit": bool(ranked) and ranked[0] == expected_root_cause,
        "top3_hit": rank_of_truth is not None and rank_of_truth <= 3,
        "impacted_recall": (
            len(impacted & set(ranked)) / len(impacted) if impacted else None
        ),
        "path_coverage": len(path & set(ranked)) / len(path) if path else None,
    }
    return _upsert(
        db,
        CorrelationEvaluation,
        {"correlation_run_id": correlation_run_id, "label_source": label_source},
        {"metrics": metrics},
    )
