"""Stage 3 关联分析测试：模型 / 领域逻辑 / 任务 / 端到端评测（Hit@1）。"""
import inspect
from datetime import datetime, timedelta

import pytest
from sqlalchemy.exc import IntegrityError

from aiops_platform.db.base import Base
from aiops_platform.db.models_correlation import AnomalyEvent, CorrelationRun, RootCauseCandidate
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules import correlation as corr
from aiops_platform.modules.correlation import (
    AlertEvent,
    AnomalyPoint,
    build_adjacency,
    organize_anomaly_events,
    rank_candidates,
)


# ---------- Task 1: 数据模型 ----------

def test_correlation_tables_registered():
    """TR1.1：conftest autouse 的 init_db() 已创建三张 M4 表。"""
    tables = Base.metadata.tables
    for name in ("correlation_runs", "anomaly_events", "root_cause_candidates"):
        assert name in tables


def test_correlation_models_roundtrip():
    """TR1.2：三模型插入回读，JSON 字段往返不丢失结构。"""
    db = get_session_factory()()
    try:
        run = CorrelationRun(
            detection_run_id="drun_x",
            dataset_version_id="dsv_x",
            result_summary={"events": 1, "candidates": 2},
        )
        db.add(run)
        db.flush()
        crid = run.correlation_run_id

        ev = AnomalyEvent(
            correlation_run_id=crid,
            event_start=datetime(2026, 1, 15, 10, 0),
            event_end=datetime(2026, 1, 15, 10, 14),
            participant_entities=["ent_a", "ent_b"],
            severity="HIGH",
            time_relation={"ent_a": "precedes", "ent_b": "synchronous"},
            source_refs={"detection_run_id": "drun_x"},
        )
        cand = RootCauseCandidate(
            correlation_run_id=crid,
            rank=1,
            score=0.9,
            entity_id="ent_a",
            evidence=[{"type": "topology", "summary": "leaf in impact path", "ref": "gs_1"}],
            uncertainty="根因候选，非已确认真实根因",
        )
        db.add_all([ev, cand])
        db.commit()

        run2 = db.get(CorrelationRun, crid)
        assert run2.result_summary == {"events": 1, "candidates": 2}

        ev2 = db.query(AnomalyEvent).filter_by(correlation_run_id=crid).one()
        assert ev2.participant_entities == ["ent_a", "ent_b"]
        assert ev2.time_relation == {"ent_a": "precedes", "ent_b": "synchronous"}
        assert ev2.source_refs == {"detection_run_id": "drun_x"}

        c2 = db.query(RootCauseCandidate).filter_by(correlation_run_id=crid).one()
        assert c2.rank == 1
        assert c2.evidence[0]["type"] == "topology"
        assert c2.uncertainty is not None
    finally:
        db.close()


def test_root_cause_candidate_unique_rank_per_run():
    """AC4：同一 correlation_run 内 rank 不可重复（唯一索引生效）。"""
    db = get_session_factory()()
    try:
        run = CorrelationRun(detection_run_id="drun_y")
        db.add(run)
        db.flush()
        crid = run.correlation_run_id
        db.add(RootCauseCandidate(correlation_run_id=crid, rank=1, score=0.5, entity_id="ent_a", evidence=[]))
        db.add(RootCauseCandidate(correlation_run_id=crid, rank=1, score=0.4, entity_id="ent_b", evidence=[]))
        with pytest.raises(IntegrityError):
            db.commit()
    finally:
        db.close()


# ---------- Task 2: 领域逻辑纯函数（events / correlator / ranker） ----------

# core_scenario 拓扑：source → target = caller → callee
_SCENARIO_EDGES = [
    ("api-gateway", "order-service"),
    ("order-service", "payment-service"),
    ("order-service", "inventory-service"),
    ("payment-service", "payment-db"),
]


def _pt(entity_id, start, score, end=None, metrics_used=("cpu",), raw=None):
    refs = {"metrics_used": list(metrics_used)}
    if raw is not None:
        refs["raw_score"] = raw
    return AnomalyPoint(
        entity_id=entity_id,
        start_time=start,
        end_time=end or (start + timedelta(minutes=1)),
        anomaly_score=score,
        source_refs=refs,
    )


def _scenario_points():
    """core_scenario 形状的合成异常点：payment-db 最早异常（10:05），逐级传播。"""
    base = datetime(2026, 1, 15, 10, 0)
    return [
        _pt("payment-db", base + timedelta(minutes=5), 0.95),
        _pt("payment-service", base + timedelta(minutes=6), 0.90),
        _pt("order-service", base + timedelta(minutes=7), 0.85),
        _pt("api-gateway", base + timedelta(minutes=7), 0.80),
    ]


def test_tr2_1_event_participants_equal_input_set():
    """TR2.1 / AC3：事件参与实体并集 == 输入 anomalous subject_id 集合。"""
    points = _scenario_points()
    events = organize_anomaly_events(points, gap_minutes=5)
    union = set()
    for ev in events:
        union.update(ev.participant_entities)
    assert union == {p.entity_id for p in points}


def test_tr2_2_rank_contiguous_and_fields():
    """TR2.2 / AC4：rank 从 1 连续递增，含 score / evidence / uncertainty。"""
    cands = rank_candidates(_scenario_points(), build_adjacency(_SCENARIO_EDGES))
    assert len(cands) == 4
    assert [c.rank for c in cands] == [1, 2, 3, 4]
    for c in cands:
        assert c.score > 0
        assert isinstance(c.evidence, list) and c.evidence
        assert c.uncertainty and "非已确认" in c.uncertainty


def test_tr2_3_evidence_no_fabricated_log_trace():
    """TR2.3 / AC5：每个候选至少一项 metric/topology 依据，无伪造 log/trace。"""
    cands = rank_candidates(_scenario_points(), build_adjacency(_SCENARIO_EDGES))
    for c in cands:
        types = {e["type"] for e in c.evidence}
        assert types & {"metric", "topology"}, types
        assert not (types & {"log", "trace"}), types


def test_tr2_4_no_graph_still_returns_candidates():
    """TR2.4 / AC6：无图快照时不抛错且返回非空候选（降级为时间 + 分数）。"""
    cands = rank_candidates(_scenario_points(), adjacency=None)
    assert cands
    assert [c.rank for c in cands] == [1, 2, 3, 4]


def test_tr2_5_empty_inputs_return_empty():
    """TR2.5 / AC7：空异常集合 → 空候选 / 空事件。"""
    assert rank_candidates([]) == []
    assert rank_candidates([], build_adjacency(_SCENARIO_EDGES)) == []
    assert organize_anomaly_events([]) == []


def test_tr2_6_deterministic_ranking():
    """TR2.6 / NFR6：相同输入两次调用排序完全一致。"""
    adj = build_adjacency(_SCENARIO_EDGES)
    pts = _scenario_points()
    a = rank_candidates(pts, adj)
    b = rank_candidates(pts, adj)
    assert [(c.entity_id, c.rank, c.score) for c in a] == [(c.entity_id, c.rank, c.score) for c in b]


def test_tr2_7_payment_db_rank_one():
    """TR2.7 / AC8 子集：合成 core_scenario 数据下 rank=1 为 payment-db。"""
    adj = build_adjacency(_SCENARIO_EDGES)
    alerts = [AlertEvent("payment-db", datetime(2026, 1, 15, 10, 5), "ALERT")]
    cands = rank_candidates(_scenario_points(), adj, alerts)
    assert cands[0].rank == 1
    assert cands[0].entity_id == "payment-db"
    # 影响路径实体均进入候选；未异常的 inventory-service 不进入
    ids = {c.entity_id for c in cands}
    assert {"payment-service", "order-service", "api-gateway"} <= ids
    assert "inventory-service" not in ids


def test_tr2_8_rank_explainability_rubric():
    """TR2.8 / AC11：打分依据在代码中清晰表达，与 evidence 项一一对应（自评分 ≥1）。"""
    src = inspect.getsource(corr.ranker)
    for kw in (
        "depended_by_ratio",
        "propagates_to_ratio",
        "onset_bonus",
        "normalized_anomaly_score",
        "persistence_ratio",
        "has_early_alert",
    ):
        assert kw in src, f"ranker 源码缺少打分依据说明: {kw}"
    adj = build_adjacency(_SCENARIO_EDGES)
    alerts = [AlertEvent("payment-db", datetime(2026, 1, 15, 10, 5), "ALERT")]
    top = rank_candidates(_scenario_points(), adj, alerts)[0]
    types = {e["type"] for e in top.evidence}
    assert "metric" in types      # 对应 normalized_anomaly_score
    assert "persistence" in types  # 对应 persistence_ratio
    assert "topology" in types    # 对应 depended_by_ratio / propagates_to_ratio
    assert "event" in types       # 对应 has_early_alert
    assert "time" in types        # 对应 onset_bonus（打分加项与 evidence 严格 1:1）


# ---------- 回归：双向拓扑打分（RCAEval 中游根因，替代旧 sink 偏好） ----------

# RCAEval RE2-OB 形状：入口 → 中游根因 → 下游依赖，另有叶子数据库
_RCAEVAL_EDGES = [
    ("frontend", "checkoutservice"),
    ("frontend", "productcatalogservice"),
    ("checkoutservice", "paymentservice"),
    ("checkoutservice", "emailservice"),
    ("paymentservice", "payment-db"),
]


def _rcaeval_points():
    """中游 checkoutservice 最早异常；入口与末端依赖均被波及。"""
    base = datetime(2026, 1, 15, 10, 0)
    return [
        _pt("checkoutservice", base + timedelta(minutes=5), 0.90),
        _pt("frontend", base + timedelta(minutes=6), 0.95),
        _pt("productcatalogservice", base + timedelta(minutes=6), 0.80),
        _pt("paymentservice", base + timedelta(minutes=7), 0.85),
        _pt("emailservice", base + timedelta(minutes=7), 0.70),
        _pt("payment-db", base + timedelta(minutes=8), 0.60),
    ]


def test_regression_midchain_root_outranks_sink_leaf():
    """回归：中游根因 checkoutservice 应排在所有末端叶子之前。

    旧公式给 sink 叶子 +5，把 payment-db 排到中游根因之前（checkout rank=5）；
    双向拓扑公式使其升至第 2；拓扑改为按异常实体比例归一化后升至第 1。
    """
    cands = rank_candidates(_rcaeval_points(), build_adjacency(_RCAEVAL_EDGES))
    ranks = {c.entity_id: c.rank for c in cands}
    assert ranks["checkoutservice"] == 1
    for leaf in ("payment-db", "paymentservice", "emailservice", "productcatalogservice"):
        assert ranks[leaf] > ranks["checkoutservice"], f"{leaf} 不应排在根因之前: {ranks}"

    topo = next(e for e in next(c for c in cands if c.entity_id == "checkoutservice").evidence if e["type"] == "topology")
    assert "depended_by=1" in topo["summary"]
    assert "propagates_to=3" in topo["summary"]
    # 旧 sink 字段不再出现在证据里，避免打分项与证据不一致
    assert "is_sink" not in topo["summary"]


def test_regression_core_scenario_root_still_rank_one():
    """回归：双向打分不得让 core_scenario 的 payment-db 失去第 1。"""
    adj = build_adjacency(_SCENARIO_EDGES)
    alerts = [AlertEvent("payment-db", datetime(2026, 1, 15, 10, 5), "ALERT")]
    cands = rank_candidates(_scenario_points(), adj, alerts)
    assert cands[0].entity_id == "payment-db"
    # api-gateway 传播范围最大（3），但未被依赖，分数仍低于 payment-db（被依赖 3）
    gateway = next(c for c in cands if c.entity_id == "api-gateway")
    assert gateway.rank > 1


def test_regression_persistence_outranks_single_window_spike():
    """持续多个窗口的实体应排在单窗口高分毛刺之前（对应 TT loss 的真实特征）。

    旧公式只看 max anomaly_score 与拓扑，单窗口毛刺容易靠高分/拓扑领先；
    加入 persistence_ratio 后，持续异常的根因实体排序更高。
    """
    base = datetime(2026, 1, 15, 10, 0)
    points = [
        _pt("sustained-service", base + timedelta(minutes=i), 0.60, raw=4.0 + i)
        for i in range(10)
    ]
    points.append(_pt("spike-service", base + timedelta(minutes=3), 0.99, raw=40.0))

    cands = rank_candidates(points)
    ranks = {c.entity_id: c.rank for c in cands}
    assert ranks["sustained-service"] == 1
    assert ranks["spike-service"] == 2
    persist = next(
        e for e in next(c for c in cands if c.entity_id == "sustained-service").evidence
        if e["type"] == "persistence"
    )
    assert "anomalous_windows=10/10" in persist["summary"]


def test_regression_same_onset_entities_share_onset_bonus():
    """回归：同分钟 onset 的实体必须共享同一档加分，不能按随机 entity_id 打破并列。

    ingest 生成的 entity_id 是随机 UUID；旧实现用 (onset, entity_id) 排序，同一分钟异常的
    多个实体会随机拿到 +3/+2/+1/0，导致同一数据集重复运行排名抖动。
    """
    base = datetime(2026, 1, 15, 10, 5)
    points = [
        _pt("ent-c", base, 0.90),
        _pt("ent-a", base, 0.90),
        _pt("ent-b", base, 0.90),
    ]
    cands = rank_candidates(points)
    summaries = {
        c.entity_id: next(e["summary"] for e in c.evidence if e["type"] == "time")
        for c in cands
    }
    assert all("onset_rank=1" in s for s in summaries.values())


def test_regression_extreme_raw_outlier_is_winsorized():
    """回归：单个极端离群 raw（如网络丢包的 1e12）不应把其余实体归一化压到接近 0。

    旧实现除以全局 max raw，1e12 会把 2e4 级实体压到约 0.36；
    p90 缩尾后应保留其相对强度（>0.45），且多数普通实体仍接近 0。
    """
    norms = corr.ranker._normalized_raw_scores(
        {"extreme": 1e12, "strong": 2e4, "a": 10.0, "b": 10.0, "c": 10.0}
    )
    assert norms["extreme"] == 1.0
    assert norms["strong"] > 0.45
    assert norms["a"] < 0.2
    assert corr.ranker._normalized_raw_scores({}) == {}
    assert corr.ranker._normalized_raw_scores({"only": 5.0}) == {"only": 1.0}


# ---------- Task 3: Celery 异步任务 + 持久化编排 ----------

from aiops_platform.api.routers.tasks import dispatch_task  # noqa: E402
from aiops_platform.core.enums import BusinessResultCode, TaskStatus, TaskType  # noqa: E402
from aiops_platform.core.ids import new_id  # noqa: E402
from aiops_platform.db.models import TaskEvent  # noqa: E402
from aiops_platform.db.models_correlation import (  # noqa: E402
    AnomalyEvent as AnomalyEventRow,
    CorrelationRun,
    RootCauseCandidate as RootCauseCandidateRow,
)
from aiops_platform.db.models_data import (  # noqa: E402
    DatasetVersion,
    EntityMapping,
    GraphEdge,
    GraphSnapshot,
)
from aiops_platform.db.models_detection import DetectionResult, DetectionRun  # noqa: E402

_ENTITIES = ["api-gateway", "order-service", "payment-service", "payment-db", "inventory-service"]
_SEED_EDGES = [
    ("api-gateway", "order-service"),
    ("order-service", "payment-service"),
    ("order-service", "inventory-service"),
    ("payment-service", "payment-db"),
]


def _seed_detection_run(db, anomalous=True, with_graph=True):
    """在内存库直接播种一次检测运行（含异常结果 + 可选图快照），返回 run_id/dsv_id/映射。"""
    dsv = DatasetVersion(dataset_name="seed_core", version="v1")
    db.add(dsv)
    db.flush()
    dsv_id = dsv.dataset_version_id
    ext_to_ent: dict[str, str] = {}
    for ext in _ENTITIES:
        ent = new_id("ent")
        ext_to_ent[ext] = ent
        db.add(EntityMapping(entity_id=ent, source_id=dsv_id, external_entity_id=ext))
    db.flush()

    drun = DetectionRun(dataset_version_id=dsv_id, detector_key="statistical_zscore")
    db.add(drun)
    db.flush()
    base = datetime(2026, 1, 15, 10, 0)
    if anomalous:
        spec = [("payment-db", 5, 0.95), ("payment-service", 6, 0.90),
                ("order-service", 7, 0.85), ("api-gateway", 7, 0.80)]
    else:
        spec = [("payment-db", 5, 0.10)]
    for ext, off, score in spec:
        db.add(
            DetectionResult(
                detection_run_id=drun.detection_run_id,
                subject_type="ENTITY_TIME_WINDOW",
                subject_id=ext_to_ent[ext],
                start_time=base + timedelta(minutes=off),
                end_time=base + timedelta(minutes=off + 1),
                anomaly_score=score,
                predicted_label="ANOMALOUS" if anomalous else "NORMAL",
                source_refs={"metrics_used": ["cpu"]},
            )
        )
    if with_graph:
        gsp = GraphSnapshot(graph_type="SERVICE_TOPOLOGY", dataset_version_id=dsv_id, node_count=5, edge_count=4)
        db.add(gsp)
        db.flush()
        for s, t in _SEED_EDGES:
            db.add(GraphEdge(graph_snapshot_id=gsp.graph_snapshot_id, source_node_id=ext_to_ent[s], target_node_id=ext_to_ent[t]))
    db.commit()
    return drun.detection_run_id, dsv_id, ext_to_ent


def test_tr3_1_correlation_task_lifecycle():
    """TR3.1 / AC1：触发关联分析产生 ROOT_CAUSE_ANALYSIS 任务 + RUNNING→SUCCEEDED 事件链。"""
    db = get_session_factory()()
    try:
        drun_id, dsv_id, _ = _seed_detection_run(db, anomalous=True)
        task = dispatch_task(
            db, TaskType.ROOT_CAUSE_ANALYSIS.value, {"detection_run_id": drun_id}, dataset_version_id=dsv_id
        )
        assert task.task_type == TaskType.ROOT_CAUSE_ANALYSIS.value
        # eager 模式下 .delay() 同步执行完成
        assert task.status == TaskStatus.SUCCEEDED.value
        events = db.query(TaskEvent).filter_by(task_id=task.task_id).order_by(TaskEvent.id).all()
        statuses = [e.to_status for e in events]
        assert "RUNNING" in statuses and statuses[-1] == "SUCCEEDED"
    finally:
        db.close()


def test_tr3_2_correlation_persists_events_and_candidates():
    """TR3.2 / AC2/AC4：含异常的运行分析后持久化 ≥1 事件 + ≥1 候选，关联同一 run，rank 连续。"""
    db = get_session_factory()()
    try:
        drun_id, dsv_id, ext_to_ent = _seed_detection_run(db, anomalous=True)
        task = dispatch_task(
            db, TaskType.ROOT_CAUSE_ANALYSIS.value, {"detection_run_id": drun_id}, dataset_version_id=dsv_id
        )
        crun_id = task.output_refs["correlation_run_id"]

        run = db.get(CorrelationRun, crun_id)
        assert run is not None and run.detection_run_id == drun_id

        evs = db.query(AnomalyEventRow).filter_by(correlation_run_id=crun_id).all()
        cands = db.query(RootCauseCandidateRow).filter_by(correlation_run_id=crun_id).order_by(RootCauseCandidateRow.rank).all()
        assert len(evs) >= 1
        assert len(cands) >= 1
        assert [c.rank for c in cands] == list(range(1, len(cands) + 1))
        # 合成数据下 rank=1 应为 payment-db
        assert cands[0].entity_id == ext_to_ent["payment-db"]
    finally:
        db.close()


def test_tr3_3_no_anomaly_returns_no_candidate():
    """TR3.3 / AC7：无异常的运行 → SUCCEEDED + NO_ROOT_CAUSE_CANDIDATE，无事件无候选。"""
    db = get_session_factory()()
    try:
        drun_id, dsv_id, _ = _seed_detection_run(db, anomalous=False)
        task = dispatch_task(
            db, TaskType.ROOT_CAUSE_ANALYSIS.value, {"detection_run_id": drun_id}, dataset_version_id=dsv_id
        )
        assert task.status == TaskStatus.SUCCEEDED.value
        assert task.business_result_code == BusinessResultCode.NO_ROOT_CAUSE_CANDIDATE.value
        crun_id = task.output_refs["correlation_run_id"]
        assert db.query(AnomalyEventRow).filter_by(correlation_run_id=crun_id).count() == 0
        assert db.query(RootCauseCandidateRow).filter_by(correlation_run_id=crun_id).count() == 0
    finally:
        db.close()


# ---------- Task 4: API 路由 + schemas + 实体名解析 ----------

def _poll_task(client, task_id):
    last = None
    for _ in range(30):
        last = client.get(f"/api/tasks/{task_id}").json()
        if last["status"] in {s.value for s in TaskStatus.terminal()}:
            return last
    return last


def test_tr4_1_create_and_run_via_api(client):
    """TR4.1 / AC1：POST /api/correlation/runs 返回 task_id，任务完成。"""
    db = get_session_factory()()
    try:
        drun_id, dsv_id, _ = _seed_detection_run(db, anomalous=True)
    finally:
        db.close()
    r = client.post("/api/correlation/runs", json={"detection_run_id": drun_id})
    assert r.status_code == 202
    body = r.json()
    assert body["task_id"]
    assert body["task_type"] == TaskType.ROOT_CAUSE_ANALYSIS.value
    t = _poll_task(client, body["task_id"])
    assert t["status"] == TaskStatus.SUCCEEDED.value


def test_tr4_2_detail_resolves_entity_name(client):
    """TR4.2：GET 详情的候选包含外部实体名（entity_name=payment-db），不是原始 ent_。"""
    db = get_session_factory()()
    try:
        drun_id, dsv_id, ext_to_ent = _seed_detection_run(db, anomalous=True)
    finally:
        db.close()
    r = client.post("/api/correlation/runs", json={"detection_run_id": drun_id})
    crun_id = _poll_task(client, r.json()["task_id"])["output_refs"]["correlation_run_id"]

    detail = client.get(f"/api/correlation/runs/{crun_id}").json()
    cands = detail["candidates"]
    assert cands
    top = next(c for c in cands if c["rank"] == 1)
    assert top["entity_name"] == "payment-db"
    assert top["entity_id"].startswith("ent_")
    # 事件参与实体也解析出可读名
    assert detail["events"]
    names = {n for ev in detail["events"] for n in ev["participant_names"]}
    assert "payment-db" in names

    # 不存在运行 → 404
    assert client.get("/api/correlation/runs/crun_nonexistent").status_code == 404


def test_tr4_3_list_pagination_empty_safe(client):
    """TR4.3：GET /api/correlation/runs 分页可用，空库返回空列表不报错。"""
    r = client.get("/api/correlation/runs")
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 0 and body["items"] == []

    # 播种一条后能列出
    db = get_session_factory()()
    try:
        drun_id, dsv_id, _ = _seed_detection_run(db, anomalous=True)
    finally:
        db.close()
    client.post("/api/correlation/runs", json={"detection_run_id": drun_id})
    r2 = client.get("/api/correlation/runs", params={"limit": 10})
    assert r2.status_code == 200
    assert r2.json()["total"] >= 1


# ---------- Task 5: Hit@1 端到端评测（检测 → 关联 → 候选排序） ----------

def _ingest_core(client) -> str:
    r = client.post("/api/datasets", json={"dataset_name": "sc001", "preset_scenario": "core_scenario"})
    assert r.status_code == 202
    body = r.json()
    dsv_id = body["dataset"]["dataset_version_id"]
    t = _poll_task(client, body["task"]["task_id"])
    assert t["status"] == "SUCCEEDED" and t["business_result_code"] == "INGESTION_COMPLETE"
    return dsv_id


def test_tr5_1_hit_at_one_payment_db(client, assets_dir):
    """TR5.1 / AC8：端到端后 rank=1 候选外部名 == root_cause_expected.root_cause_entity（payment-db）。"""
    import json

    expected = json.loads((assets_dir / "expected" / "root_cause_expected.json").read_text(encoding="utf-8"))

    dsv_id = _ingest_core(client)
    # 构建服务拓扑图快照
    g = client.post(f"/api/datasets/{dsv_id}/graph")
    assert g.status_code == 202
    assert _poll_task(client, g.json()["task"]["task_id"])["status"] == "SUCCEEDED"
    # 统计检测
    d = client.post("/api/detection/runs", json={"dataset_version_id": dsv_id, "detector_key": "statistical_zscore"})
    assert d.status_code == 202
    drun_id = _poll_task(client, d.json()["task_id"])["output_refs"]["detection_run_id"]
    # 关联分析
    c = client.post("/api/correlation/runs", json={"detection_run_id": drun_id})
    assert c.status_code == 202
    crun_id = _poll_task(client, c.json()["task_id"])["output_refs"]["correlation_run_id"]

    detail = client.get(f"/api/correlation/runs/{crun_id}").json()
    top = next(x for x in detail["candidates"] if x["rank"] == 1)
    assert top["entity_name"] == expected["root_cause_entity"] == "payment-db"

    # TR5.2 / AC8 健壮性：影响路径实体均进入候选列表（不强制精确排名，避免过度拟合）
    names = {x["entity_name"] for x in detail["candidates"]}
    for ent in expected["impacted_entities"]:
        assert ent in names, f"影响路径实体 {ent} 未出现在候选列表: {sorted(names)}"
    # 真值中 inventory-service 全为 NORMAL；即使检测器误报它为异常，根因也必须排在它之前
    if "inventory-service" in names:
        inv = next(x for x in detail["candidates"] if x["entity_name"] == "inventory-service")
        assert top["rank"] < inv["rank"]


# ---------- 回归：历史脏数据 evidence 为字符串时详情接口不得 500 ----------

def test_regression_detail_tolerates_legacy_string_evidence(client):
    """回归（关联页「服务内部错误」）：历史种子把 evidence 写成字符串列表，
    详情接口应规整为 dict 并返回 200，不得因单条坏数据拖垮整页 500。"""
    db = get_session_factory()()
    try:
        run = CorrelationRun(detection_run_id="drun_legacy", dataset_version_id="dsv_legacy")
        db.add(run)
        db.flush()
        crid = run.correlation_run_id
        db.add(
            RootCauseCandidate(
                correlation_run_id=crid,
                rank=1,
                score=0.9,
                entity_id="ent_a",
                evidence=["payment-db 异常分数高", {"type": "metric", "summary": "ok"}],
                uncertainty="medium",
            )
        )
        db.commit()
    finally:
        db.close()

    r = client.get(f"/api/correlation/runs/{crid}")
    assert r.status_code == 200, r.text  # 修复前为 500「服务内部错误」
    cands = r.json()["candidates"]
    assert len(cands) == 1
    ev = cands[0]["evidence"]
    assert all(isinstance(e, dict) for e in ev)
    # 字符串条目被规整为 {type: unknown, summary}；dict 条目原样保留并补全默认字段
    assert ev[0] == {"type": "unknown", "summary": "payment-db 异常分数高", "ref": None}
    assert ev[1] == {"type": "metric", "summary": "ok", "ref": None}
