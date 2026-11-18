"""Stage 4 Task 6：诊断持久化编排 + API（触发 / 列表 / 详情）。对应 TR-6.1..6.3。

离线：sqlite 内存库 + monkeypatch ``tasks.diagnosis`` 的 store/embedder/llm 工厂为
内存/伪实现，Celery eager 同步执行，不依赖真实 Qdrant / 网络 LLM（NFR-1）。
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from aiops_platform.core.time import utcnow
from aiops_platform.db.models import TaskEvent, TaskRun
from aiops_platform.db.models_correlation import AnomalyEvent, CorrelationRun, RootCauseCandidate
from aiops_platform.db.models_data import (
    DatasetVersion,
    Entity,
    EntityMapping,
    GraphEdge,
    GraphSnapshot,
    MetricRecord,
)
from aiops_platform.db.models_detection import DetectionResult, DetectionRun
from aiops_platform.db.models_diagnosis import DiagnosisRun
from aiops_platform.db.session import get_session_factory
from aiops_platform.main import app
from aiops_platform.modules.diagnosis import MockLLM
from aiops_platform.modules.knowledge import FakeEmbedder, InMemoryVectorStore
from aiops_platform.modules.knowledge.types import EmbeddedChunk
from aiops_platform.tasks import diagnosis as diagnosis_task


def _seed_correlation_run() -> str:
    """向共享 sqlite 灌入 core 风格关联运行（order→payment→payment-db），返回 correlation_run_id。"""
    db = get_session_factory()()
    try:
        now = utcnow()
        dsv = DatasetVersion(dataset_name="core_scenario", version="v1")
        db.add(dsv)
        db.flush()

        ents: dict[str, Entity] = {}
        for ext_id, ent_type in [
            ("order-service", "service"),
            ("payment-service", "service"),
            ("payment-db", "database"),
        ]:
            e = Entity(entity_type=ent_type, entity_name=ext_id, dataset_version_id=dsv.dataset_version_id)
            db.add(e)
            db.flush()
            ents[ext_id] = e
            db.add(
                EntityMapping(
                    entity_id=e.entity_id,
                    source_id=dsv.dataset_version_id,
                    source_namespace="core_scenario",
                    external_entity_type=ent_type,
                    external_entity_id=ext_id,
                )
            )

        gsp = GraphSnapshot(graph_type="CALL_GRAPH", dataset_version_id=dsv.dataset_version_id)
        db.add(gsp)
        db.flush()
        db.add(
            GraphEdge(
                graph_snapshot_id=gsp.graph_snapshot_id,
                source_node_id=ents["order-service"].entity_id,
                target_node_id=ents["payment-service"].entity_id,
                edge_type="CALLS",
            )
        )
        db.add(
            GraphEdge(
                graph_snapshot_id=gsp.graph_snapshot_id,
                source_node_id=ents["payment-service"].entity_id,
                target_node_id=ents["payment-db"].entity_id,
                edge_type="CALLS",
            )
        )

        det = DetectionRun(dataset_version_id=dsv.dataset_version_id, detector_key="demo_detector")
        db.add(det)
        db.flush()
        for ext_id, score in [("payment-db", 0.95), ("payment-service", 0.7), ("order-service", 0.4)]:
            db.add(
                DetectionResult(
                    detection_run_id=det.detection_run_id,
                    subject_type="ENTITY_TIME_WINDOW",
                    subject_id=ents[ext_id].entity_id,
                    start_time=now - timedelta(minutes=5),
                    end_time=now,
                    anomaly_score=score,
                    predicted_label="ANOMALY",
                    source_refs=[{"type": "metric", "id": f"m_{ext_id}"}],
                )
            )
        for ext_id, val in [("payment-db", 0.99), ("payment-service", 1.2)]:
            db.add(
                MetricRecord(
                    dataset_version_id=dsv.dataset_version_id,
                    event_time=now,
                    entity_id=ents[ext_id].entity_id,
                    metric_name="cpu_usage",
                    metric_value=val,
                    metric_unit="ratio",
                )
            )

        crun = CorrelationRun(
            dataset_version_id=dsv.dataset_version_id,
            detection_run_id=det.detection_run_id,
            started_at=now,
            finished_at=now,
            result_summary={"events": 1, "candidates": 2},
        )
        db.add(crun)
        db.flush()
        db.add(
            AnomalyEvent(
                correlation_run_id=crun.correlation_run_id,
                participant_entities=[ents["payment-db"].entity_id, ents["payment-service"].entity_id],
                severity="HIGH",
                event_start=now - timedelta(minutes=5),
                event_end=now,
            )
        )
        for rank, (ext_id, score) in enumerate([("payment-db", 0.92), ("payment-service", 0.6)], start=1):
            db.add(
                RootCauseCandidate(
                    correlation_run_id=crun.correlation_run_id,
                    rank=rank,
                    score=score,
                    entity_id=ents[ext_id].entity_id,
                    evidence=[{"type": "metric", "summary": f"{ext_id} 异常分数高", "ref": None}],
                    uncertainty="medium",
                )
            )
        db.commit()
        return crun.correlation_run_id
    finally:
        db.close()


@pytest.fixture
def diag_api(monkeypatch):
    """注入内存 store/embedder/llm + 灌入一条关联运行，返回 (client, correlation_run_id)。"""
    store = InMemoryVectorStore()
    emb = FakeEmbedder()
    text = "payment-db 连接池耗尽排查：检查连接数与 processlist，调整连接池上限"
    vec = emb.embed([text])[0]
    store.upsert(
        [EmbeddedChunk(doc_id="kdoc_demo", chunk_index=0, text=text, vector=vec, source="kdoc_demo.md")]
    )
    # monkeypatch 模块级工厂（测试结束自动还原），避免真实 Qdrant / 网络 LLM
    monkeypatch.setattr(diagnosis_task, "_resolve_store", lambda: store)
    monkeypatch.setattr(diagnosis_task, "_resolve_embedder", lambda: emb)
    monkeypatch.setattr(diagnosis_task, "_resolve_llm", lambda: MockLLM())
    crun_id = _seed_correlation_run()
    with TestClient(app) as c:
        yield c, crun_id


# ---------- TR-6.1：POST 创建 DIAGNOSIS 任务并到达 SUCCEEDED，事件链完整 ----------

def test_tr6_1_post_creates_diagnosis_task_and_event_chain(diag_api):
    client, crun_id = diag_api
    r = client.post("/api/diagnosis/runs", json={"correlation_run_id": crun_id})
    assert r.status_code == 202, r.text
    body = r.json()
    task_id = body["task_id"]
    assert body["task_type"] == "DIAGNOSIS"
    # eager 模式下 .delay() 已同步执行完成
    assert body["status"] == "SUCCEEDED"

    db = get_session_factory()()
    try:
        events = db.scalars(
            select(TaskEvent).where(TaskEvent.task_id == task_id).order_by(TaskEvent.id)
        ).all()
        statuses = [e.to_status for e in events]
        # PENDING → QUEUED → RUNNING → SUCCEEDED
        assert statuses == ["PENDING", "QUEUED", "RUNNING", "SUCCEEDED"], statuses
    finally:
        db.close()


# ---------- TR-6.2：GET 详情返回关联到输入 correlation_run_id 的报告 + 工具调用 ----------

def test_tr6_2_get_detail_returns_report_and_tool_calls(diag_api):
    client, crun_id = diag_api
    r = client.post("/api/diagnosis/runs", json={"correlation_run_id": crun_id})
    assert r.status_code == 202, r.text
    task_id = r.json()["task_id"]

    # 通过 task_id 找到持久化的 DiagnosisRun
    db = get_session_factory()()
    try:
        dr = db.scalar(select(DiagnosisRun).where(DiagnosisRun.task_id == task_id))
    finally:
        db.close()
    assert dr is not None, "诊断图成功后应落库 DiagnosisRun"
    diag_id = dr.diagnosis_run_id

    detail = client.get(f"/api/diagnosis/runs/{diag_id}")
    assert detail.status_code == 200, detail.text
    body = detail.json()
    assert body["run"]["diagnosis_run_id"] == diag_id
    assert body["run"]["correlation_run_id"] == crun_id
    assert body["run"]["task_id"] == task_id
    assert body["run"]["status"] == "SUCCEEDED"
    # 报告 JSON 非空且结构完整（AC-7 六字段）
    assert body["report"] is not None
    for field in ("phenomena", "candidates", "evidence", "reasoning", "uncertainty", "to_confirm"):
        assert field in body["report"], f"报告缺字段: {field}"
    # 工具调用记录非空
    assert isinstance(body["tool_calls"], list) and body["tool_calls"]

    # 列表接口可见该运行
    lst = client.get("/api/diagnosis/runs")
    assert lst.status_code == 200
    assert any(it["diagnosis_run_id"] == diag_id for it in lst.json()["items"])

    # 不存在运行 → 404 平台统一错误
    nf = client.get("/api/diagnosis/runs/diag_nonexistent")
    assert nf.status_code == 404
    assert nf.json()["error"]["error_code"] == "DIAGNOSIS_RUN_NOT_FOUND"


# ---------- TR-6.3：不存在的 correlation_run_id 走统一错误，不产生半完成记录 ----------

def test_tr6_3_nonexistent_correlation_run_rejected_no_half_record(diag_api):
    client, _ = diag_api
    db = get_session_factory()()
    try:
        before_tasks = db.scalar(select(func.count()).select_from(TaskRun)) or 0
        before_diag = db.scalar(select(func.count()).select_from(DiagnosisRun)) or 0
    finally:
        db.close()

    r = client.post("/api/diagnosis/runs", json={"correlation_run_id": "crun_does_not_exist"})
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["error_code"] == "CORRELATION_RUN_NOT_FOUND"
    assert err["error_category"] == "VALIDATION_ERROR"

    db = get_session_factory()()
    try:
        # 未创建任何 TaskRun / DiagnosisRun（路由预校验，无半完成记录）
        assert (db.scalar(select(func.count()).select_from(TaskRun)) or 0) == before_tasks
        assert (db.scalar(select(func.count()).select_from(DiagnosisRun)) or 0) == before_diag
    finally:
        db.close()
