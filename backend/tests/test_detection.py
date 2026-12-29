"""Stage 2 异常检测引擎测试：覆盖 AC-1 ~ AC-7（AC-9 不回归由全量套件验证）。

用例命名映射验收标准：test_acN_...。仅本测试目录允许读取 docs/.../expected/。
依赖 conftest 的 sqlite 内存库 + Celery eager 模式（不依赖 MySQL / 外网）。
"""
import csv
import inspect
from datetime import datetime
from pathlib import Path

import pytest

from aiops_platform.core.enums import TaskStatus
from aiops_platform.core.errors import PlatformError
from aiops_platform.db.models import TaskEvent
from aiops_platform.db.models_data import EntityMapping, MetricRecord
from aiops_platform.db.models_detection import DetectionResult, DetectionRun
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.detection import load_detectors, registry
from aiops_platform.modules.detection.base import FeatureBlock
from aiops_platform.modules.detection.evaluation import compute_metrics
from aiops_platform.tasks.detection import run_detection

TERMINAL = {s.value for s in TaskStatus.terminal()}


def _session():
    return get_session_factory()()


def _poll(client, task_id):
    last = None
    for _ in range(30):
        last = client.get(f"/api/tasks/{task_id}").json()
        if last["status"] in TERMINAL:
            return last
    return last


def _floor_naive(value):
    """对齐到分钟并剥离 tzinfo，消除 SQLite 回读剥离 tz 的差异（与真值分钟粒度连接）。"""
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return value.replace(tzinfo=None, second=0, microsecond=0)


def _ingest_core(client) -> str:
    """导入 core_scenario 预置数据集，返回 dataset_version_id。"""
    r = client.post("/api/datasets", json={"dataset_name": "sc001", "preset_scenario": "core_scenario"})
    assert r.status_code == 202
    body = r.json()
    dsv_id = body["dataset"]["dataset_version_id"]
    t = _poll(client, body["task"]["task_id"])
    assert t["status"] == "SUCCEEDED"
    assert t["business_result_code"] == "INGESTION_COMPLETE"
    return dsv_id


def _run_detection(client, dsv_id: str, detector_key: str = "statistical_zscore") -> dict:
    """创建检测运行并等待完成，返回终态任务 dict。"""
    r = client.post("/api/detection/runs", json={"dataset_version_id": dsv_id, "detector_key": detector_key})
    assert r.status_code == 202
    task = r.json()
    t = _poll(client, task["task_id"])
    assert t["status"] == "SUCCEEDED", t
    return t


def test_redelivered_detection_keeps_original_run_and_results(client):
    """同一条 Celery 消息再次送达，不应重新生成检测运行、结果或状态事件。"""
    original = _run_detection(client, _ingest_core(client))
    task_id = original["task_id"]
    result = run_detection.run(task_id)
    assert result == {key: original[key] for key in ("task_id", "status", "business_result_code")}
    with _session() as db:
        runs = db.query(DetectionRun).filter_by(task_id=task_id).all()
        assert (len(runs), db.query(DetectionResult).count()) == (1, 75)
        assert runs[0].detection_run_id == original["output_refs"]["detection_run_id"]
    assert _poll(client, task_id) == original


def _entity_external_map(db, dsv_id: str) -> dict[str, str]:
    """内部 ent_ → 真值外部 entity_id（按 source_id=dsv_id 作用域）。"""
    rows = db.query(EntityMapping).filter_by(source_id=dsv_id).all()
    return {r.entity_id: r.external_entity_id for r in rows}


def _read_ground_truth(assets_dir: Path) -> list[dict]:
    """读取 expected/detection_ground_truth.csv（仅测试可读），返回对齐后的真值行。"""
    path = assets_dir / "expected" / "detection_ground_truth.csv"
    rows: list[dict] = []
    with open(path, encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("scenario_id") != "SC-001":
                continue
            rows.append(
                {
                    "timestamp": _floor_naive(r["timestamp"]),
                    "entity_id": r["entity_id"],
                    "anomaly_label": r["anomaly_label"],
                }
            )
    return rows


def _predicted_rows(db, run_id: str, ent_to_ext: dict[str, str]) -> list[dict]:
    """从 DetectionResult 构造 compute_metrics 输入（内部 ent_ 已映射为外部 entity_id）。"""
    results = db.query(DetectionResult).filter_by(detection_run_id=run_id).all()
    rows: list[dict] = []
    for r in results:
        external = ent_to_ext.get(r.subject_id)
        assert external is not None, f"subject_id 无外部映射: {r.subject_id}"
        rows.append(
            {
                "timestamp": _floor_naive(r.start_time),
                "entity_id": external,
                "predicted_label": r.predicted_label,
                "anomaly_score": r.anomaly_score,
            }
        )
    return rows


# ---------------- AC-1: 统一检测器接口与注册表 ----------------

def test_ac1_registry():
    load_detectors()
    detectors = registry.list()
    assert len(detectors) >= 2, f"注册表应至少 2 个检测器，实际 {len(detectors)}"
    keys = {d["detector_key"] for d in detectors}
    assert "statistical_zscore" in keys
    assert "isolation_forest" in keys
    for d in detectors:
        assert d["detector_key"] and d["version"]
        cls = registry.get(d["detector_key"])
        assert hasattr(cls, "detect")

    # 非法 key 抛明确错误，不静默降级
    with pytest.raises(PlatformError) as exc:
        registry.get("detector_does_not_exist")
    assert exc.value.error_code == "DETECTOR_NOT_FOUND"
    assert exc.value.http_status == 400


def _feature_block(entities: list[str], feature_names: list[str], rows: list[list[float]]) -> FeatureBlock:
    """按 entity-major 顺序构造特征块，便于在纯函数层验证检测语义。"""
    n_times = len(rows) // len(entities)
    times = [datetime(2026, 1, 1, 0, i) for i in range(n_times)]
    return FeatureBlock(
        dataset_version_id=None,
        window_start=times[0],
        window_end=times[-1],
        entities=entities,
        times=times,
        feature_names=feature_names,
        values=rows,
    )


def test_statistical_zero_variance_scale_and_score_normalization():
    """零方差基线不能把同量级的微小漂移放大成异常，输出分数应统一有界。"""
    load_detectors()
    detector = registry.get("statistical_zscore")()
    time_shift = [[187646000.0], [187646000.0]]  # 大基数上 +0.013%，不是故障
    real_shift = [[110.0], [110.0]]  # +10%，应被检出
    from_zero = [[0.133], [0.133]]  # 零基线出现非零值，应被检出
    features = _feature_block(
        ["stable_large", "real_shift", "zero_baseline"],
        ["mem"],
        [[187621000.0]] * 5 + time_shift + [[100.0]] * 5 + real_shift + [[0.0]] * 5 + from_zero,
    )

    rows = detector.detect(features)
    by_entity_time = {(r.subject_id, r.start_time): r for r in rows}
    stable = by_entity_time[("stable_large", features.times[-1])]
    shifted = by_entity_time[("real_shift", features.times[-1])]
    zero_baseline = by_entity_time[("zero_baseline", features.times[-1])]

    # 25,000 / 187,621,000 ≈ 0.013%，旧实现得到 z=2.5e13
    assert stable.predicted_label == "NORMAL"
    assert stable.raw_score < 1.0
    # 100 → 110 是 10% 偏移，使用 1% 相对方差下界后 z=10；多指标仅 1 票但属于强信号
    assert shifted.predicted_label == "ANOMALOUS"
    assert shifted.raw_score == pytest.approx(10.0)
    assert shifted.anomaly_score == pytest.approx(10.0 / 11.0)
    assert zero_baseline.predicted_label == "ANOMALOUS"
    for row in rows:
        assert row.anomaly_score is None or 0.0 <= row.anomaly_score <= 1.0
        assert row.source_refs["normalization"] == "z/(1+z)"


def test_statistical_single_point_moderate_spike_suppressed_but_severe_allowed():
    """中等强度单点毛刺降级为 NORMAL；强信号单点仍应检出（真实故障可能只持续一个窗口）。"""
    load_detectors()
    detector = registry.get("statistical_zscore")()
    features = _feature_block(
        ["moderate_spike", "severe_spike"],
        ["a", "b"],
        [[100.0, 100.0]] * 5 + [[104.0, 104.0]] + [[100.0, 100.0]] * 2
        + [[100.0, 100.0]] * 5 + [[110.0, 100.0]] + [[100.0, 100.0]] * 2,
    )

    rows = detector.detect(features)
    moderate = next(
        r for r in rows if r.subject_id == "moderate_spike" and r.start_time == features.times[5]
    )
    severe = next(
        r for r in rows if r.subject_id == "severe_spike" and r.start_time == features.times[5]
    )

    assert moderate.raw_score == pytest.approx(4.0)
    assert moderate.source_refs["metric_votes"] == 2
    assert moderate.source_refs["candidate"] is True
    assert moderate.source_refs["severe"] is False
    assert moderate.predicted_label == "NORMAL"
    assert severe.raw_score == pytest.approx(10.0)
    assert severe.source_refs["severe"] is True
    assert severe.predicted_label == "ANOMALOUS"


def test_statistical_robust_baseline_ignores_reference_outliers():
    """参考窗口内的既有尖峰不应抬高基线上限，从而掩盖随后的持续故障。"""
    load_detectors()
    detector = registry.get("statistical_zscore")()
    # 前 5 分钟含 0.402 的历史尖峰；均值/标准差不稳健时后续 0.25 只剩 z≈0.9
    features = _feature_block(
        ["latency"],
        ["l90"],
        [[0.084], [0.039], [0.035], [0.025], [0.402]]
        + [[0.252], [0.223], [0.228]]
        + [[0.03]] * 3,
    )

    rows = detector.detect(features)
    fault = next(r for r in rows if r.start_time == features.times[5])
    assert fault.raw_score > 6.0
    assert fault.predicted_label == "ANOMALOUS"


def test_statistical_requires_multi_metric_votes_for_moderate_signal():
    """中等强度信号需要多指标共同越界；单指标孤立越界不足以判异常。"""
    load_detectors()
    detector = registry.get("statistical_zscore")()
    features = _feature_block(
        ["single_metric", "two_metrics"],
        ["a", "b"],
        (
            [[100.0, 100.0]] * 5 + [[104.0, 100.0]] * 2
            + [[100.0, 100.0]] * 5 + [[104.0, 104.0]] * 2
        ),
    )

    rows = detector.detect(features)
    single = [r for r in rows if r.subject_id == "single_metric"]
    both = [r for r in rows if r.subject_id == "two_metrics"]

    assert single[-1].raw_score == pytest.approx(4.0)
    assert single[-1].source_refs["metric_votes"] == 1
    assert all(r.predicted_label == "NORMAL" for r in single)
    assert both[-1].source_refs["metric_votes"] == 2
    assert both[-1].predicted_label == "ANOMALOUS"
    assert both[-2].predicted_label == "ANOMALOUS"


def test_features_aggregate_samples_within_minute_by_mean():
    """同一分钟多条原始采样取均值，而不是按读取顺序覆盖。"""
    from aiops_platform.modules.detection.features import build_feature_block

    db = _session()
    try:
        for minute, values in ((0, [100.0, 200.0]), (1, [300.0])):
            for v in values:
                db.add(
                    MetricRecord(
                        dataset_version_id="dsv_feature_test",
                        entity_id="ent_feature_test",
                        metric_name="cpu",
                        event_time=datetime(2026, 1, 1, 0, minute),
                        metric_value=v,
                    )
                )
        db.commit()
        fb = build_feature_block(db, "dsv_feature_test")
    finally:
        db.close()

    assert fb.entities == ["ent_feature_test"]
    assert [row[0] for row in fb.values] == [pytest.approx(150.0), pytest.approx(300.0)]
    assert fb.metadata["time_aggregation"] == "mean of raw samples within each 1-min window"


# ---------------- AC-2: 基础检测在真实数据上运行并产出结果 ----------------

def test_ac2_statistical_on_core_scenario(client, assets_dir):
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "statistical_zscore")
    assert t["business_result_code"] == "ANOMALY_DETECTED"
    run_id = t["output_refs"]["detection_run_id"]

    db = _session()
    try:
        results = db.query(DetectionResult).filter_by(detection_run_id=run_id).all()
        assert len(results) == 75  # 5 实体 × 15 时间点

        # 字段齐全
        for r in results:
            assert r.subject_type == "ENTITY_TIME_WINDOW"
            assert r.subject_id.startswith("ent_")
            assert r.start_time is not None and r.end_time is not None
            assert r.anomaly_score is not None
            assert r.predicted_label in {"NORMAL", "ANOMALOUS"}

        # payment-db 在异常窗口 10:05–10:14 至少 1 个 ANOMALOUS
        ent_to_ext = _entity_external_map(db, dsv_id)
        payment_ent = next(ent for ent, ext in ent_to_ext.items() if ext == "payment-db")
        anomalous_in_window = [
            r for r in results
            if r.subject_id == payment_ent
            and r.predicted_label == "ANOMALOUS"
            and datetime(2026, 1, 15, 10, 5) <= _floor_naive(r.start_time) <= datetime(2026, 1, 15, 10, 14)
        ]
        assert len(anomalous_in_window) >= 1
    finally:
        db.close()


def test_ac2b_isolation_forest_on_core_scenario(client, assets_dir):
    """对比基线 IsolationForest 端到端回归（advisory：原仅手动/冒烟验证，补 e2e 防回归）。"""
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "isolation_forest")
    assert t["status"] == "SUCCEEDED"
    run_id = t["output_refs"]["detection_run_id"]

    db = _session()
    try:
        results = db.query(DetectionResult).filter_by(detection_run_id=run_id).all()
        assert len(results) == 75  # 5 实体 × 15 时间点
        # core_scenario 数据完整无缺失 → 不应出现 UNDECIDED
        labels = {r.predicted_label for r in results}
        assert labels <= {"NORMAL", "ANOMALOUS"}
        # 对比基线不应全判正常（random_state=42 确定性，冒烟实测 67 个异常）
        assert any(r.predicted_label == "ANOMALOUS" for r in results)
        for r in results:
            assert r.subject_type == "ENTITY_TIME_WINDOW"
            assert r.subject_id.startswith("ent_")
            assert r.anomaly_score is not None
    finally:
        db.close()


# ---------------- AC-3: 检测任务生命周期可追溯 ----------------

def test_ac3_detection_task_lifecycle(client, assets_dir):
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "statistical_zscore")
    task_id = t["task_id"]

    assert t["status"] == "SUCCEEDED"
    assert t["business_result_code"] == "ANOMALY_DETECTED"
    assert t["output_refs"] and t["output_refs"].get("detection_run_id")

    db = _session()
    try:
        events = db.query(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.id).all()
        assert len(events) >= 4
        statuses = [e.to_status for e in events]
        assert statuses[0] == "PENDING"
        assert "QUEUED" in statuses and "RUNNING" in statuses
        assert statuses[-1] == "SUCCEEDED"

        run_id = t["output_refs"]["detection_run_id"]
        assert db.query(DetectionResult).filter_by(detection_run_id=run_id).count() == 75
    finally:
        db.close()


# ---------------- AC-4: 检测结果持久化与查询 ----------------

def test_ac4_results_query_and_filters(client, assets_dir):
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "statistical_zscore")
    run_id = t["output_refs"]["detection_run_id"]

    db = _session()
    try:
        total_db = db.query(DetectionResult).filter_by(detection_run_id=run_id).count()
        anomalous_db = (
            db.query(DetectionResult)
            .filter_by(detection_run_id=run_id, predicted_label="ANOMALOUS")
            .count()
        )
        ent_to_ext = _entity_external_map(db, dsv_id)
        payment_ent = next(ent for ent, ext in ent_to_ext.items() if ext == "payment-db")
        payment_db_count = (
            db.query(DetectionResult).filter_by(detection_run_id=run_id, subject_id=payment_ent).count()
        )
    finally:
        db.close()

    # 总数与库内一致
    resp = client.get(f"/api/detection/runs/{run_id}/results").json()
    assert resp["total"] == total_db == 75

    # 按 predicted_label 过滤
    resp_anom = client.get(f"/api/detection/runs/{run_id}/results", params={"predicted_label": "ANOMALOUS"}).json()
    assert resp_anom["total"] == anomalous_db
    assert all(it["predicted_label"] == "ANOMALOUS" for it in resp_anom["items"])

    # 按 entity_id 过滤（内部 ent_）
    resp_ent = client.get(f"/api/detection/runs/{run_id}/results", params={"entity_id": payment_ent}).json()
    assert resp_ent["total"] == payment_db_count == 15
    assert all(it["subject_id"] == payment_ent for it in resp_ent["items"])

    # 不存在运行 → 404
    assert client.get("/api/detection/runs/drun_nonexistent/results").status_code == 404


# ---------------- AC-5: 预测与真值粒度对齐（覆盖率 100%） ----------------

def test_ac5_prediction_truth_coverage(client, assets_dir):
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "statistical_zscore")
    run_id = t["output_refs"]["detection_run_id"]

    db = _session()
    try:
        ent_to_ext = _entity_external_map(db, dsv_id)
        predicted = _predicted_rows(db, run_id, ent_to_ext)
    finally:
        db.close()

    ground_truth = _read_ground_truth(assets_dir)
    assert len(ground_truth) == 75

    metrics = compute_metrics(predicted, ground_truth)
    # 连接覆盖率 100%：每条预测行都匹配到真值行，无悬空键
    assert metrics["matched"] == len(predicted) == 75
    assert metrics["n_ground_truth"] == 75


# ---------------- AC-6: 评价指标计算（真实数据 recall>0 + 合成边界） ----------------

def test_ac6_compute_metrics_real_and_synthetic(client, assets_dir):
    dsv_id = _ingest_core(client)
    t = _run_detection(client, dsv_id, "statistical_zscore")
    run_id = t["output_refs"]["detection_run_id"]

    db = _session()
    try:
        ent_to_ext = _entity_external_map(db, dsv_id)
        predicted = _predicted_rows(db, run_id, ent_to_ext)
    finally:
        db.close()

    ground_truth = _read_ground_truth(assets_dir)
    metrics = compute_metrics(predicted, ground_truth)

    # 真实数据：至少检出 1 个真值异常点
    assert metrics["recall"] > 0
    # 指标值域合法
    for k in ("precision", "recall", "f1"):
        assert 0.0 <= metrics[k] <= 1.0, (k, metrics[k])
    for k in ("auc_roc", "auc_pr"):
        v = metrics[k]
        assert v is None or 0.0 <= v <= 1.0, (k, v)

    # 合成边界 1：全正类 → AUC 因单一类别返回 None，不崩溃
    all_pos_pred = [{"timestamp": datetime(2026, 1, 1, i), "entity_id": "e", "predicted_label": "ANOMALOUS", "anomaly_score": 0.9} for i in range(3)]
    all_pos_gt = [{"timestamp": datetime(2026, 1, 1, i), "entity_id": "e", "anomaly_label": "ANOMALOUS"} for i in range(3)]
    m1 = compute_metrics(all_pos_pred, all_pos_gt)
    assert m1["recall"] == 1.0 and m1["precision"] == 1.0
    assert m1["auc_roc"] is None and m1["auc_pr"] is None

    # 合成边界 2：全负类 → AUC None，不崩溃
    all_neg_pred = [{"timestamp": datetime(2026, 1, 1, i), "entity_id": "e", "predicted_label": "NORMAL", "anomaly_score": 0.1} for i in range(3)]
    all_neg_gt = [{"timestamp": datetime(2026, 1, 1, i), "entity_id": "e", "anomaly_label": "NORMAL"} for i in range(3)]
    m2 = compute_metrics(all_neg_pred, all_neg_gt)
    assert m2["auc_roc"] is None and m2["auc_pr"] is None
    assert m2["tp"] == 0 and m2["fp"] == 0 and m2["fn"] == 0

    # 合成边界 3：混合样本 → AUC 可计算且在 [0,1]
    mixed_pred = [
        {"timestamp": datetime(2026, 1, 1, 0), "entity_id": "e", "predicted_label": "ANOMALOUS", "anomaly_score": 0.9},
        {"timestamp": datetime(2026, 1, 1, 1), "entity_id": "e", "predicted_label": "NORMAL", "anomaly_score": 0.2},
    ]
    mixed_gt = [
        {"timestamp": datetime(2026, 1, 1, 0), "entity_id": "e", "anomaly_label": "ANOMALOUS"},
        {"timestamp": datetime(2026, 1, 1, 1), "entity_id": "e", "anomaly_label": "NORMAL"},
    ]
    m3 = compute_metrics(mixed_pred, mixed_gt)
    assert m3["auc_roc"] is not None and 0.0 <= m3["auc_roc"] <= 1.0

    # 纯函数：无文件 IO、无 expected 字面量
    src = inspect.getsource(compute_metrics)
    assert "open(" not in src
    assert "expected" not in src


# ---------------- AC-7: 真值目录隔离（业务代码无 expected 路径字面量） ----------------

def test_ac7_expected_isolation():
    import aiops_platform

    pkg_root = Path(aiops_platform.__file__).resolve().parent
    offenders = []
    for sub in ("modules/detection", "tasks", "api"):
        for p in (pkg_root / sub).rglob("*.py"):
            text = p.read_text(encoding="utf-8")
            if "expected/" in text or "expected\\" in text:
                offenders.append(str(p.relative_to(pkg_root.parent)))
    assert not offenders, f"业务代码引用了真值目录 expected: {offenders}"
