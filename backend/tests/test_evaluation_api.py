"""阶段 1 验收：检测/根因离线评价落库 + 评价与总览接口。

边界：真值只在测试内读取（conftest.assets_dir），业务代码不读。
"""
import csv
import json

from aiops_platform.core.enums import TaskStatus
from aiops_platform.db.models_detection import DetectionEvaluation
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.evaluation import (
    evaluate_correlation_run,
    evaluate_detection_run,
)


def _session():
    return get_session_factory()()


def _poll(client, task_id):
    last = None
    for _ in range(30):
        last = client.get(f"/api/tasks/{task_id}").json()
        if last["status"] in {s.value for s in TaskStatus.terminal()}:
            return last
    return last


def _ingest_core(client) -> str:
    r = client.post("/api/datasets", json={"dataset_name": "sc001", "preset_scenario": "core_scenario"})
    assert r.status_code == 202
    body = r.json()
    t = _poll(client, body["task"]["task_id"])
    assert t["status"] == "SUCCEEDED"
    return body["dataset"]["dataset_version_id"]


def _detect(client, dsv_id: str) -> str:
    r = client.post("/api/detection/runs", json={"dataset_version_id": dsv_id, "detector_key": "statistical_zscore"})
    assert r.status_code == 202
    return _poll(client, r.json()["task_id"])["output_refs"]["detection_run_id"]


def _correlate(client, drun_id: str) -> str:
    r = client.post("/api/correlation/runs", json={"detection_run_id": drun_id})
    assert r.status_code == 202
    return _poll(client, r.json()["task_id"])["output_refs"]["correlation_run_id"]


def _detection_truth(assets_dir) -> list[dict]:
    rows: list[dict] = []
    with open(assets_dir / "expected" / "detection_ground_truth.csv", encoding="utf-8-sig", newline="") as f:
        for r in csv.DictReader(f):
            if r.get("scenario_id") == "SC-001":
                rows.append(
                    {
                        "timestamp": r["timestamp"],
                        "entity_id": r["entity_id"],
                        "anomaly_label": r["anomaly_label"],
                    }
                )
    return rows


def _root_truth(assets_dir) -> dict:
    return json.loads((assets_dir / "expected" / "root_cause_expected.json").read_text(encoding="utf-8"))


def test_detection_evaluation_roundtrip(client, assets_dir):
    """评价写库幂等，且 GET 接口返回同一份指标。"""
    dsv_id = _ingest_core(client)
    drun_id = _detect(client, dsv_id)
    truth = _detection_truth(assets_dir)
    assert len(truth) == 75

    db = _session()
    try:
        ev1 = evaluate_detection_run(
            db, drun_id, truth, label_source="expected/detection_ground_truth.csv"
        )
        db.commit()
        first_id = ev1.evaluation_id
        metrics = ev1.metrics
        ev2 = evaluate_detection_run(
            db, drun_id, truth, label_source="expected/detection_ground_truth.csv"
        )
        db.commit()
        assert ev2.evaluation_id == first_id, "同一运行重复评价应更新而非新增"
        assert db.query(DetectionEvaluation).filter_by(detection_run_id=drun_id).count() == 1
    finally:
        db.close()

    assert metrics["matched"] == 75
    assert metrics["n_ground_truth"] == 75
    assert metrics["recall"] > 0
    assert 0.0 <= metrics["precision"] <= 1.0
    assert metrics["n_unmapped"] == 0

    resp = client.get(f"/api/detection/runs/{drun_id}/evaluation")
    assert resp.status_code == 200
    body = resp.json()
    assert body["evaluation_id"] == first_id
    assert body["metrics"]["matched"] == 75
    assert body["label_source"].endswith("detection_ground_truth.csv")

    # 未评价的运行返回 null，不报错
    drun2 = _detect(client, dsv_id)
    r2 = client.get(f"/api/detection/runs/{drun2}/evaluation")
    assert r2.status_code == 200 and r2.json() is None

    # 运行不存在 → 404
    assert client.get("/api/detection/runs/drun_nonexistent/evaluation").status_code == 404


def test_detection_heatmap(client):
    """热力矩阵维度 = 实体数 × 时间点数，且真值异常格有分数。"""
    dsv_id = _ingest_core(client)
    drun_id = _detect(client, dsv_id)

    resp = client.get(f"/api/detection/runs/{drun_id}/heatmap")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["entities"]) == 5
    assert len(body["times"]) == 15
    assert len(body["values"]) == 5
    assert all(len(row) == 15 for row in body["values"])
    assert "payment-db" in body["entities"]

    row = body["entities"].index("payment-db")
    col = 5  # 10:05 UTC 为故障开始分钟
    assert body["values"][row][col] is not None
    assert body["labels"][row][col] == "ANOMALOUS"


def test_correlation_evaluation_top1(client, assets_dir):
    """根因 Top-1 命中 payment-db，排名与影响面覆盖率落库可查。"""
    dsv_id = _ingest_core(client)
    g = client.post(f"/api/datasets/{dsv_id}/graph")
    assert _poll(client, g.json()["task"]["task_id"])["status"] == "SUCCEEDED"
    drun_id = _detect(client, dsv_id)
    crun_id = _correlate(client, drun_id)
    truth = _root_truth(assets_dir)

    db = _session()
    try:
        ev = evaluate_correlation_run(
            db,
            crun_id,
            expected_root_cause=truth["root_cause_entity"],
            expected_impacted=truth.get("impacted_entities"),
            expected_path=truth.get("expected_dependency_path"),
            label_source="expected/root_cause_expected.json",
        )
        db.commit()
        metrics = ev.metrics
    finally:
        db.close()

    assert metrics["predicted_top1"] == "payment-db"
    assert metrics["root_cause_rank"] == 1
    assert metrics["top1_hit"] is True
    assert metrics["top3_hit"] is True
    assert metrics["impacted_recall"] == 1.0
    assert metrics["path_coverage"] == 1.0
    assert metrics["n_unmapped"] == 0

    body = client.get(f"/api/correlation/runs/{crun_id}/evaluation").json()
    assert body["metrics"]["top1_hit"] is True
    assert body["label_source"].endswith("root_cause_expected.json")

    # 未评价的关联运行 → null；不存在 → 404
    assert client.get("/api/correlation/runs/crun_nonexistent/evaluation").status_code == 404


def test_overview_summary(client, assets_dir):
    """总览聚合计数、KPI 与最新运行，评价未写入时 KPI 为 null 而不报错。"""
    dsv_id = _ingest_core(client)
    drun_id = _detect(client, dsv_id)

    empty = client.get("/api/overview/summary").json()
    assert empty["dataset"]["dataset_version_id"] == dsv_id
    assert empty["counts"]["metrics"] == 300
    assert empty["counts"]["entities"] == 5
    assert empty["counts"]["detection_runs"] == 1
    assert empty["detection_evaluation"] is None
    assert empty["latest"]["detection"]["detection_run_id"] == drun_id
    by_key = {k["key"]: k for k in empty["kpis"]}
    assert by_key["precision"]["value"] is None
    assert by_key["detection_coverage"]["hint"].endswith("/75")

    db = _session()
    try:
        evaluate_detection_run(db, drun_id, _detection_truth(assets_dir))
        db.commit()
    finally:
        db.close()

    body = client.get(f"/api/overview/summary?dataset_version_id={dsv_id}").json()
    assert body["detection_evaluation"] is not None
    by_key = {k["key"]: k for k in body["kpis"]}
    assert by_key["precision"]["value"] is not None
    assert by_key["recall"]["value"] is not None
    assert by_key["f1"]["value"] is not None
