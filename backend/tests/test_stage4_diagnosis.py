"""Stage 4 Task 5：M6 LangGraph 诊断图 + 受控工具 + 报告约束。对应 TR-5.1..5.6。

全部离线：sqlite 内存库 + InMemoryVectorStore + FakeEmbedder + MockLLM，
不依赖真实 Qdrant / 网络 LLM（FR-13 / NFR-1）。
"""
from datetime import timedelta

import pytest

from aiops_platform.core.time import utcnow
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
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.diagnosis import AC7_FIELDS, MockLLM, run_diagnosis
from aiops_platform.modules.diagnosis import tools as T
from aiops_platform.modules.knowledge import FakeEmbedder, InMemoryVectorStore
from aiops_platform.modules.knowledge.types import EmbeddedChunk


@pytest.fixture
def diag_fixture():
    """构造一个 core 风格关联运行：order→payment→payment-db，top 候选 payment-db。"""
    db = get_session_factory()()
    try:
        now = utcnow()
        dsv = DatasetVersion(dataset_name="core_scenario", version="v1")
        db.add(dsv)
        db.flush()

        ents = {}
        for ext_id, ent_type in [
            ("order-service", "service"),
            ("payment-service", "service"),
            ("payment-db", "database"),
        ]:
            e = Entity(entity_type=ent_type, entity_name=ext_id, dataset_version_id=dsv.dataset_version_id)
            db.add(e)
            db.flush()
            ents[ext_id] = e
            db.add(EntityMapping(
                entity_id=e.entity_id, source_id=dsv.dataset_version_id,
                source_namespace="core_scenario", external_entity_type=ent_type,
                external_entity_id=ext_id,
            ))

        gsp = GraphSnapshot(graph_type="CALL_GRAPH", dataset_version_id=dsv.dataset_version_id)
        db.add(gsp)
        db.flush()
        db.add(GraphEdge(graph_snapshot_id=gsp.graph_snapshot_id,
                         source_node_id=ents["order-service"].entity_id,
                         target_node_id=ents["payment-service"].entity_id, edge_type="CALLS"))
        db.add(GraphEdge(graph_snapshot_id=gsp.graph_snapshot_id,
                         source_node_id=ents["payment-service"].entity_id,
                         target_node_id=ents["payment-db"].entity_id, edge_type="CALLS"))

        det = DetectionRun(dataset_version_id=dsv.dataset_version_id, detector_key="demo_detector")
        db.add(det)
        db.flush()
        for ext_id, score in [("payment-db", 0.95), ("payment-service", 0.7), ("order-service", 0.4)]:
            db.add(DetectionResult(
                detection_run_id=det.detection_run_id, subject_type="ENTITY_TIME_WINDOW",
                subject_id=ents[ext_id].entity_id, start_time=now - timedelta(minutes=5),
                end_time=now, anomaly_score=score, predicted_label="ANOMALY",
                source_refs=[{"type": "metric", "id": f"m_{ext_id}"}],
            ))
        # 指标记录
        for ext_id, val in [("payment-db", 0.99), ("payment-service", 1.2)]:
            db.add(MetricRecord(
                dataset_version_id=dsv.dataset_version_id, event_time=now,
                entity_id=ents[ext_id].entity_id, metric_name="cpu_usage",
                metric_value=val, metric_unit="ratio",
            ))

        crun = CorrelationRun(
            dataset_version_id=dsv.dataset_version_id, detection_run_id=det.detection_run_id,
            started_at=now, finished_at=now, result_summary={"events": 1, "candidates": 2},
        )
        db.add(crun)
        db.flush()
        db.add(AnomalyEvent(
            correlation_run_id=crun.correlation_run_id,
            participant_entities=[ents["payment-db"].entity_id, ents["payment-service"].entity_id],
            severity="HIGH", event_start=now - timedelta(minutes=5), event_end=now,
        ))
        for rank, (ext_id, score) in enumerate([("payment-db", 0.92), ("payment-service", 0.6)], start=1):
            db.add(RootCauseCandidate(
                correlation_run_id=crun.correlation_run_id, rank=rank, score=score,
                entity_id=ents[ext_id].entity_id,
                evidence=[{"type": "metric", "summary": f"{ext_id} 异常分数高", "ref": None}],
                uncertainty="medium",
            ))
        db.commit()
        yield {
            "db": db,
            "correlation_run_id": crun.correlation_run_id,
            "dataset_version_id": dsv.dataset_version_id,
            "entities": ents,
            "detection_run_id": det.detection_run_id,
        }
    finally:
        db.close()


def _make_store_with_knowledge(emb, doc_id="kdoc_demo", text="payment-db 连接池耗尽排查"):
    store = InMemoryVectorStore()
    vec = emb.embed([text])[0]
    store.upsert([EmbeddedChunk(doc_id=doc_id, chunk_index=0, text=text, vector=vec, source=f"{doc_id}.md")])
    return store


# ---------- TR-5.1：mock LLM 下图执行到结束，报告六类字段齐全 ----------

def test_tr5_1_graph_completes_with_ac7_fields(diag_fixture):
    emb = FakeEmbedder()
    store = InMemoryVectorStore()  # 空知识库
    final = run_diagnosis(diag_fixture["correlation_run_id"], diag_fixture["db"], store, MockLLM(), emb)
    report = final["report"]
    assert report is not None
    assert all(f in report for f in AC7_FIELDS), f"缺字段: {set(AC7_FIELDS) - set(report)}"
    assert isinstance(report["phenomena"], list)
    assert isinstance(report["candidates"], list)
    assert report["candidates"][0]["entity_name"] == "payment-db"
    assert report["candidates"][0]["rank"] == 1


# ---------- TR-5.2：每条证据 ref_type+ref_id 能解析到真实来源，无悬空引用 ----------

def test_tr5_2_evidence_refs_resolvable(diag_fixture):
    emb = FakeEmbedder()
    store = _make_store_with_knowledge(emb, doc_id="kdoc_payment")
    db = diag_fixture["db"]
    final = run_diagnosis(diag_fixture["correlation_run_id"], db, store, MockLLM(), emb)
    report = final["report"]
    assert report["evidence"], "证据为空"

    for ev in report["evidence"]:
        assert ev["ref_type"] in {"detection_result", "metric_record", "graph_edge", "knowledge", "log_record", "span_record"}
        assert ev["ref_id"], f"证据缺少 ref_id: {ev}"
        assert ev["available"] is True
        # 解析到真实来源
        if ev["ref_type"] == "knowledge":
            assert ev["ref_id"] == "kdoc_payment"  # 确为我们导入的文档
        elif ev["ref_type"] == "detection_result":
            assert db.get(DetectionResult, ev["ref_id"]) is not None
        elif ev["ref_type"] == "metric_record":
            assert db.get(MetricRecord, ev["ref_id"]) is not None
        elif ev["ref_type"] == "graph_edge":
            gsp_id = ev["ref_id"].split(":", 1)[0]
            assert db.get(GraphSnapshot, gsp_id) is not None


# ---------- TR-5.3：logs/traces 缺失返回 unavailable，报告无伪造日志/trace 文本 ----------

def test_tr5_3_logs_traces_unavailable_no_fabrication(diag_fixture):
    dsv_id = diag_fixture["dataset_version_id"]
    db = diag_fixture["db"]
    # 直接工具层断言
    logs = T.get_logs(dsv_id, db)
    traces = T.get_traces(dsv_id, db)
    assert logs["available"] is False and logs["items"] == []
    assert traces["available"] is False and traces["items"] == []

    emb = FakeEmbedder()
    final = run_diagnosis(diag_fixture["correlation_run_id"], db, InMemoryVectorStore(), MockLLM(), emb)
    report = final["report"]
    unavail = {u["tool"] for u in report["unavailable_sources"]}
    assert "get_logs" in unavail and "get_traces" in unavail

    # 报告全文（含 facts/evidence/reasoning）不含伪造的日志/trace 正文
    blob = str(report)
    # 不存在随机日志行特征（core_scenario 无 logs，故不应出现 log body 文本）
    assert "ERROR" not in blob or "缺失数据源" in blob  # reasoning 可能提到缺失，不算伪造正文
    # 证据中无 log_record/span_record 类型（因为数据缺失）
    assert all(ev["ref_type"] not in {"log_record", "span_record"} for ev in report["evidence"])


# ---------- TR-5.4：报告 facts ⊆ 工具返回集，LLM 未凭空补充实体/数值 ----------

def test_tr5_4_facts_subset_of_tool_outputs(diag_fixture):
    emb = FakeEmbedder()
    db = diag_fixture["db"]
    final = run_diagnosis(diag_fixture["correlation_run_id"], db, InMemoryVectorStore(), MockLLM(), emb)
    report = final["report"]

    # 工具真实返回的实体集合
    det = T.get_detection_results(diag_fixture["correlation_run_id"], db)
    met = T.get_metrics(diag_fixture["dataset_version_id"], db)
    tool_entity_ids = {it["entity_id"] for it in det["items"]} | {it["entity_id"] for it in met["items"]}

    # 报告 facts 的实体全部来自工具返回
    fact_entity_ids = {f["entity_id"] for f in report["facts"] if f.get("entity_id")}
    assert fact_entity_ids.issubset(tool_entity_ids), f"出现工具未返回的实体: {fact_entity_ids - tool_entity_ids}"

    # facts 的 ref_id 真实存在
    det_ids = {it["ref_id"] for it in det["items"]}
    met_ids = {it["ref_id"] for it in met["items"]}
    for f in report["facts"]:
        if f["ref_type"] == "detection_result":
            assert f["ref_id"] in det_ids
        elif f["ref_type"] == "metric_record":
            assert f["ref_id"] in met_ids


# ---------- TR-5.5：空知识库 → NO_RELEVANT_KNOWLEDGE 标记，流程不中断 ----------

def test_tr5_5_empty_knowledge_marker(diag_fixture):
    emb = FakeEmbedder()
    store = InMemoryVectorStore()  # 空
    final = run_diagnosis(diag_fixture["correlation_run_id"], diag_fixture["db"], store, MockLLM(), emb)
    assert "NO_RELEVANT_KNOWLEDGE" in final["markers"]
    report = final["report"]
    assert report is not None  # 仍产出报告，不抛错
    assert report["business_result_code"] == "NO_RELEVANT_KNOWLEDGE"
    assert report["knowledge"] == []


# ---------- TR-5.6：工具调用被记录，上下文可回放 ----------

def test_tr5_6_tool_calls_recorded(diag_fixture):
    emb = FakeEmbedder()
    final = run_diagnosis(diag_fixture["correlation_run_id"], diag_fixture["db"], InMemoryVectorStore(), MockLLM(), emb)
    calls = final["tool_calls"]
    assert calls
    called = {c["tool"] for c in calls}
    for expected in ("search_knowledge", "get_detection_results", "get_metrics", "get_topology", "get_logs", "get_traces"):
        assert expected in called, f"缺少工具调用记录: {expected}"
    # 每条记录含 available + item_count
    for c in calls:
        assert "available" in c and "item_count" in c


# ---------- 回归：diagnosis 任务必须注册到 celery worker ----------

def test_regression_diagnosis_task_registered_in_celery_app():
    """回归（真实 worker 报 'Received unregistered task diagnosis.run_analysis'，任务永远 QUEUED）：
    celery_app 启动时必须已加载 tasks.diagnosis，否则 POST 诊断后 worker 丢弃消息。"""
    from aiops_platform.tasks.celery_app import celery_app

    assert "diagnosis.run_analysis" in celery_app.tasks, (
        "diagnosis.run_analysis 未注册：tasks/celery_app.py 缺少 `from . import diagnosis`"
    )
