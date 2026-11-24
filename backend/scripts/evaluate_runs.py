"""离线评价脚本：读取真值，评价已完成的检测/关联运行并写评价表。

真值来源：
- ``core_scenario``：读取 ``expected/`` 下的 CSV/JSON 文件。
- 其他预置数据集（如 ``rcaeval``）：读取库内 ``GroundTruthLabel``（ROOT_CAUSE + INJECT_TIME），
  检测真值按"注入时刻至运行窗口结束、根因服务为异常"推导，根因评价使用 ROOT_CAUSE 标签。

用法（容器内）：
    docker compose exec backend python scripts/evaluate_runs.py --dataset-version-id dsv_xxx

真值目录默认 ``/docs/aiops_test_assets_v1``（容器）或 ``../docs/aiops_test_assets_v1``（本地）。
真值仅本脚本与测试读取，业务代码不读。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from datetime import datetime, timedelta
from pathlib import Path

# 允许以 `python scripts/evaluate_runs.py` 方式运行时导入包
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select  # noqa: E402

from aiops_platform.db.models_correlation import CorrelationRun  # noqa: E402
from aiops_platform.db.models_data import GroundTruthLabel  # noqa: E402
from aiops_platform.db.models_detection import DetectionRun  # noqa: E402
from aiops_platform.db.session import get_session_factory, init_db  # noqa: E402
from aiops_platform.modules.evaluation import (  # noqa: E402
    evaluate_correlation_run,
    evaluate_detection_run,
    normalize_ts,
)

DEFAULT_ASSETS = Path(__file__).resolve().parents[2] / "docs" / "aiops_test_assets_v1"
CONTAINER_ASSETS = Path("/docs/aiops_test_assets_v1")
DETECTION_LABEL_SOURCE = "expected/detection_ground_truth.csv"
CORRELATION_LABEL_SOURCE = "expected/root_cause_expected.json"
RCAEVAL_DETECTION_LABEL_SOURCE = "rcaeval/inject_time+root_cause_service"
RCAEVAL_CORRELATION_LABEL_SOURCE = "rcaeval/root_cause_service"


def load_dataset_labels(db, dataset_version_id: str | None) -> dict | None:
    """读取数据集的 ROOT_CAUSE / INJECT_TIME 标签；缺失返回 None（回退文件真值）。"""
    if not dataset_version_id:
        return None
    labels = (
        db.query(GroundTruthLabel).filter_by(dataset_version_id=dataset_version_id).all()
    )
    root = next((lb for lb in labels if lb.label_type == "ROOT_CAUSE"), None)
    inject = next((lb for lb in labels if lb.label_type == "INJECT_TIME"), None)
    if root is None or inject is None or inject.event_time is None:
        return None
    return {"root_cause": root.label_value, "inject_time": inject.event_time}


def build_detection_truth_from_inject(labels: dict, window_end: datetime | None) -> list[dict]:
    """注入时刻至窗口结束，按分钟粒度把根因服务标记为异常。"""
    if window_end is None:
        return []
    start = normalize_ts(labels["inject_time"])
    end = normalize_ts(window_end)
    rows: list[dict] = []
    cursor = start
    while cursor <= end:
        rows.append(
            {
                "timestamp": cursor.isoformat(),
                "entity_id": labels["root_cause"],
                "anomaly_label": "ANOMALOUS",
            }
        )
        cursor += timedelta(minutes=1)
    return rows


def resolve_assets(explicit: str | None) -> Path:
    if explicit:
        return Path(explicit)
    if CONTAINER_ASSETS.exists():
        return CONTAINER_ASSETS
    return DEFAULT_ASSETS


def load_detection_truth(assets: Path, scenario_id: str) -> list[dict]:
    path = assets / "expected" / "detection_ground_truth.csv"
    rows: list[dict] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("scenario_id") != scenario_id:
                continue
            rows.append(
                {
                    "timestamp": r["timestamp"],
                    "entity_id": r["entity_id"],
                    "anomaly_label": r["anomaly_label"],
                }
            )
    return rows


def load_root_cause_truth(assets: Path) -> dict:
    path = assets / "expected" / "root_cause_expected.json"
    return json.loads(path.read_text(encoding="utf-8"))


def main() -> int:
    parser = argparse.ArgumentParser(description="AIOps 离线评价（检测 + 根因 Top-k）")
    parser.add_argument("--assets-dir", help="测试资产目录，默认自动探测")
    parser.add_argument("--scenario-id", default="SC-001")
    parser.add_argument("--dataset-version-id", help="仅评价该数据集；缺省评价全部")
    parser.add_argument("--detection-run-id", help="仅评价该检测运行")
    parser.add_argument("--correlation-run-id", help="仅评价该关联运行")
    args = parser.parse_args()

    assets = resolve_assets(args.assets_dir)
    detection_truth = load_detection_truth(assets, args.scenario_id)
    root_truth = load_root_cause_truth(assets)
    init_db()

    session = get_session_factory()()
    try:
        det_runs = session.scalars(
            select(DetectionRun).where(DetectionRun.finished_at.is_not(None))
        ).all()
        if args.dataset_version_id:
            det_runs = [r for r in det_runs if r.dataset_version_id == args.dataset_version_id]
        if args.detection_run_id:
            det_runs = [r for r in det_runs if r.detection_run_id == args.detection_run_id]

        detected = []
        for run in det_runs:
            labels = load_dataset_labels(session, run.dataset_version_id)
            if labels:
                truth = build_detection_truth_from_inject(labels, run.window_end)
                source = RCAEVAL_DETECTION_LABEL_SOURCE
            else:
                truth = detection_truth
                source = DETECTION_LABEL_SOURCE
            ev = evaluate_detection_run(
                session, run.detection_run_id, truth, label_source=source
            )
            detected.append(
                {
                    "detection_run_id": run.detection_run_id,
                    "detector_key": run.detector_key,
                    "label_source": source,
                    "metrics": ev.metrics,
                }
            )
        session.commit()

        corr_runs = session.scalars(select(CorrelationRun)).all()
        if args.dataset_version_id:
            corr_runs = [r for r in corr_runs if r.dataset_version_id == args.dataset_version_id]
        if args.correlation_run_id:
            corr_runs = [r for r in corr_runs if r.correlation_run_id == args.correlation_run_id]

        correlated = []
        for run in corr_runs:
            labels = load_dataset_labels(session, run.dataset_version_id)
            if labels:
                expected_root = labels["root_cause"]
                expected_impacted = None
                expected_path = None
                source = RCAEVAL_CORRELATION_LABEL_SOURCE
            else:
                expected_root = root_truth["root_cause_entity"]
                expected_impacted = root_truth.get("impacted_entities")
                expected_path = root_truth.get("expected_dependency_path")
                source = CORRELATION_LABEL_SOURCE
            ev = evaluate_correlation_run(
                session,
                run.correlation_run_id,
                expected_root_cause=expected_root,
                expected_impacted=expected_impacted,
                expected_path=expected_path,
                label_source=source,
            )
            correlated.append(
                {
                    "correlation_run_id": run.correlation_run_id,
                    "label_source": source,
                    "metrics": ev.metrics,
                }
            )
        session.commit()
    finally:
        session.close()

    print(json.dumps({"detection": detected, "correlation": correlated}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
