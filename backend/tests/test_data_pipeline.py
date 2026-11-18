"""Stage 1 数据链路测试：覆盖 AC-1 ~ AC-14。

用例命名映射验收标准：test_acN_...。仅本测试目录允许读取 docs/.../expected/。
"""
import json
from datetime import datetime
from pathlib import Path

import pytest
from sqlalchemy import inspect

from aiops_platform.core.enums import TaskStatus
from aiops_platform.core.ids import new_id
from aiops_platform.db.models import TaskEvent
from aiops_platform.db.models_data import (
    DatasetVersion,
    Entity,
    EntityMapping,
    EventRecord,
    GroundTruthLabel,
    IngestionBatch,
    LogRecord,
    MetricRecord,
    QualityIssue,
    SpanRecord,
    TopologyRelation,
)
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.data_ingestion.preset_adapter import ingest_rcaeval_case
from aiops_platform.modules.data_processing import field_mapping, layout, standardizer as sz
from aiops_platform.modules.data_processing.entity_resolver import EntityResolver
from aiops_platform.modules.data_processing.parsers import detect_format, parse_csv, parse_file
from aiops_platform.tasks.ingestion import _ingest_upload

TERMINAL = {s.value for s in TaskStatus.terminal()}


def _session():
    return get_session_factory()()


def _make_dsv(db, name="test-ds"):
    dsv = DatasetVersion(dataset_version_id=new_id("dsv"), dataset_name=name, source_type="test")
    db.add(dsv)
    db.commit()
    db.refresh(dsv)
    return dsv


def _count(db, model, dsv_id=None):
    q = db.query(model)
    if dsv_id is not None and hasattr(model, "dataset_version_id"):
        q = q.filter_by(dataset_version_id=dsv_id)
    return q.count()


def _poll(client, task_id):
    # eager 模式任务同步完成；轮询兜底异步/冒烟环境
    last = None
    for _ in range(30):
        last = client.get(f"/api/tasks/{task_id}").json()
        if last["status"] in TERMINAL:
            return last
    return last


# ---------------- AC-1: 预置数据集完整导入 ----------------

def test_ac1_core_scenario_full_ingest(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc001", "preset_scenario": "core_scenario"})
    assert r.status_code == 202
    body = r.json()
    dsv_id = body["dataset"]["dataset_version_id"]
    t = _poll(client, body["task"]["task_id"])
    assert t["status"] == "SUCCEEDED"
    assert t["business_result_code"] == "INGESTION_COMPLETE"
    db = _session()
    try:
        assert _count(db, MetricRecord, dsv_id) == 300
        assert _count(db, LogRecord, dsv_id) == 13
        assert _count(db, SpanRecord, dsv_id) == 20
        assert _count(db, EventRecord, dsv_id) == 6
        assert _count(db, Entity, dsv_id) == 5
        assert _count(db, TopologyRelation, dsv_id) == 4
    finally:
        db.close()


# ---------------- AC-2: 四种上传格式可解析 ----------------

@pytest.mark.parametrize("fname", ["upload_sample.csv", "upload_sample.json", "upload_sample.jsonl", "upload_sample.parquet"])
def test_ac2_four_formats(assets_dir, ensure_parquet_fixture, fname):
    path = assets_dir / "datasets" / "upload_formats" / fname
    db = _session()
    try:
        dsv = _make_dsv(db, f"up-{fname}")
        res = _ingest_upload(db, dsv.dataset_version_id, str(path), detect_format(path))
        assert res["count"] == 6, fname
        assert _count(db, MetricRecord, dsv.dataset_version_id) == 6
        first = (
            db.query(MetricRecord)
            .filter_by(dataset_version_id=dsv.dataset_version_id)
            .order_by(MetricRecord.event_time)
            .first()
        )
        assert first.metric_value == 82.0
        assert first.metric_name == "request_latency_p95_ms"
    finally:
        db.close()


# ---------------- AC-3: 字段别名映射 ----------------

def test_ac3_alias_field_mapping(assets_dir):
    path = assets_dir / "datasets" / "upload_formats" / "upload_alias_fields.csv"
    recs = parse_file(path)
    canon, attrs = field_mapping.map_fields(recs[0])
    # time → event_time_raw；service → entity_id；value → metric_value
    assert canon["event_time_raw"] == "2026-01-15T10:00:00Z"
    assert canon["entity_id"] == "api-gateway"
    assert canon["metric_value"] == "82.0"
    assert canon["metric_name"] == "request_latency_p95_ms"
    # 端到端入库：别名记录成功标准化
    db = _session()
    try:
        dsv = _make_dsv(db, "alias")
        _ingest_upload(db, dsv.dataset_version_id, str(path), "csv")
        m = db.query(MetricRecord).filter_by(dataset_version_id=dsv.dataset_version_id).first()
        assert m.metric_value == 82.0
        assert m.entity_id.startswith("ent_")
    finally:
        db.close()


# ---------------- AC-4 / AC-5 / AC-6: 质量检查（读取 expected 契约） ----------------

def test_ac4_5_6_quality_cases(assets_dir):
    expected = json.loads((assets_dir / "expected" / "quality_expected.json").read_text(encoding="utf-8"))
    case_map = {Path(c["file"]).name: c for c in expected["cases"]}
    base = assets_dir / "datasets" / "quality_cases"
    db = _session()
    try:
        # AC-4 缺失必需字段 → 阻断，0 条入库
        dsv = _make_dsv(db, "q-missing")
        _ingest_upload(db, dsv.dataset_version_id, str(base / "missing_required_field.csv"), "csv")
        codes = _issue_codes(db, dsv.dataset_version_id)
        assert case_map["missing_required_field.csv"]["expected"] in codes
        assert _count(db, MetricRecord, dsv.dataset_version_id) == 0

        # AC-5 非法时间戳 → 第 2 行隔离，其余入库
        dsv = _make_dsv(db, "q-invalid")
        _ingest_upload(db, dsv.dataset_version_id, str(base / "invalid_timestamp.csv"), "csv")
        codes = _issue_codes(db, dsv.dataset_version_id)
        assert case_map["invalid_timestamp.csv"]["expected"] in codes
        inv = db.query(QualityIssue).join(IngestionBatch, QualityIssue.batch_id == IngestionBatch.batch_id).filter(
            IngestionBatch.dataset_version_id == dsv.dataset_version_id,
            QualityIssue.issue_code == "INVALID_RECORD_DETECTED",
        ).first()
        assert inv.row_number == 2
        assert _count(db, MetricRecord, dsv.dataset_version_id) == 1  # 2 行 − 1 坏行

        # AC-6 重复记录 → duplicate_count=1，去重后入库
        dsv = _make_dsv(db, "q-dup")
        _ingest_upload(db, dsv.dataset_version_id, str(base / "duplicate_records.csv"), "csv")
        codes = _issue_codes(db, dsv.dataset_version_id)
        assert case_map["duplicate_records.csv"]["expected"] in codes
        dup = db.query(QualityIssue).join(IngestionBatch, QualityIssue.batch_id == IngestionBatch.batch_id).filter(
            IngestionBatch.dataset_version_id == dsv.dataset_version_id,
            QualityIssue.issue_code == "DUPLICATE_RECORD_DETECTED",
        ).first()
        assert dup.details["duplicate_count"] == case_map["duplicate_records.csv"]["expected_duplicate_count"]
        assert _count(db, MetricRecord, dsv.dataset_version_id) == 2  # 3 行 − 1 重复
    finally:
        db.close()


def _issue_codes(db, dsv_id):
    rows = (
        db.query(QualityIssue.issue_code)
        .join(IngestionBatch, QualityIssue.batch_id == IngestionBatch.batch_id)
        .filter(IngestionBatch.dataset_version_id == dsv_id)
        .all()
    )
    return [r[0] for r in rows]


# ---------------- AC-7: 实体关联与跨源映射 ----------------

def test_ac7_entity_mapping(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc", "preset_scenario": "core_scenario"})
    dsv_id = r.json()["dataset"]["dataset_version_id"]
    _poll(client, r.json()["task"]["task_id"])
    db = _session()
    try:
        m = db.query(MetricRecord).filter_by(dataset_version_id=dsv_id).first()
        assert m.entity_id.startswith("ent_")
        em = db.query(EntityMapping).filter_by(source_id=dsv_id, external_entity_id="payment-db").first()
        assert em is not None and em.entity_id.startswith("ent_")
        # inventory 先建实体 → payment-db 类型为 DATABASE
        assert db.get(Entity, em.entity_id).entity_type == "DATABASE"
    finally:
        db.close()
    # 无 inventory 的上传批次自动创建 SERVICE 实体
    path = assets_dir / "datasets" / "upload_formats" / "upload_sample.csv"
    db2 = _session()
    try:
        dsv2 = _make_dsv(db2, "up")
        _ingest_upload(db2, dsv2.dataset_version_id, str(path), "csv")
        ents = db2.query(Entity).filter_by(dataset_version_id=dsv2.dataset_version_id).all()
        assert len(ents) > 0
        assert all(e.entity_type == "SERVICE" for e in ents)
    finally:
        db2.close()


# ---------------- AC-8: 按需图构建 ----------------

def test_ac8_graph_build(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc", "preset_scenario": "core_scenario"})
    dsv_id = r.json()["dataset"]["dataset_version_id"]
    _poll(client, r.json()["task"]["task_id"])
    # 有拓扑 → 构建成功
    g = client.post(f"/api/datasets/{dsv_id}/graph")
    assert g.status_code == 202
    t = _poll(client, g.json()["task"]["task_id"])
    assert t["status"] == "SUCCEEDED"
    assert t["business_result_code"] == "GRAPH_BUILT"
    gs = client.get(f"/api/datasets/{dsv_id}/graph").json()
    assert gs["node_count"] == 5 and gs["edge_count"] == 4
    assert len(gs["nodes"]) == 5 and len(gs["edges"]) == 4
    assert all(n["entity_id"] for n in gs["nodes"])

    # 无拓扑数据集 → GRAPH_NOT_APPLICABLE 且 SUCCEEDED（非 FAILED）
    upload_path = assets_dir / "datasets" / "upload_formats" / "upload_sample.csv"
    with open(upload_path, "rb") as f:
        up = client.post(
            "/api/datasets/upload",
            files={"file": ("upload_sample.csv", f, "text/csv")},
            data={"dataset_name": "up-notopo"},
        )
    assert up.status_code == 202
    dsv2 = up.json()["dataset"]["dataset_version_id"]
    _poll(client, up.json()["task"]["task_id"])
    g2 = client.post(f"/api/datasets/{dsv2}/graph")
    t2 = _poll(client, g2.json()["task"]["task_id"])
    assert t2["status"] == "SUCCEEDED"
    assert t2["business_result_code"] == "GRAPH_NOT_APPLICABLE"
    assert client.get(f"/api/datasets/{dsv2}/graph").status_code == 404


# ---------------- AC-9: 标准化数据查询接口 ----------------

def test_ac9_metrics_query_api(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc", "preset_scenario": "core_scenario"})
    dsv_id = r.json()["dataset"]["dataset_version_id"]
    _poll(client, r.json()["task"]["task_id"])
    m = client.get(f"/api/datasets/{dsv_id}/metrics", params={"entity_id": "payment-db"}).json()
    assert m["total"] == 60  # payment-db: 4 metrics × 15 时间点
    # 可被 Stage 2 消费：每条含 event_time / entity_id / metric_name / metric_value
    assert all("event_time" in it and "metric_value" in it for it in m["items"])
    # 按 metric_name 过滤
    real = m["items"][0]["metric_name"]
    m2 = client.get(
        f"/api/datasets/{dsv_id}/metrics",
        params={"entity_id": "payment-db", "metric_name": real},
    ).json()
    assert 0 < m2["total"] < m["total"]


# ---------------- AC-10: 真值目录隔离 ----------------

def test_ac10_expected_isolation():
    import aiops_platform

    root = Path(aiops_platform.__file__).resolve().parent  # 业务包目录
    offenders = []
    for p in root.rglob("*.py"):
        text = p.read_text(encoding="utf-8")
        if "expected/" in text or "expected\\" in text:
            offenders.append(str(p.relative_to(root.parent)))
    assert not offenders, f"业务代码引用了真值目录 expected: {offenders}"
    # 仅测试目录允许引用 expected
    tests_dir = Path(__file__).resolve().parent
    refs = [p.name for p in tests_dir.rglob("*.py") if "expected" in p.read_text(encoding="utf-8")]
    assert refs  # 本测试文件即引用者之一


# ---------------- AC-11: 任务生命周期可追溯 ----------------

def test_ac11_task_lifecycle(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc", "preset_scenario": "core_scenario"})
    task_id = r.json()["task"]["task_id"]
    t = _poll(client, task_id)
    assert t["status"] == "SUCCEEDED"
    assert t["output_refs"] and t["output_refs"].get("dataset_version_id")
    assert t["output_refs"].get("batch_id")
    db = _session()
    try:
        events = db.query(TaskEvent).filter_by(task_id=task_id).order_by(TaskEvent.id).all()
        assert len(events) >= 4
        statuses = [e.to_status for e in events]
        assert statuses[0] == "PENDING"
        assert "QUEUED" in statuses and "RUNNING" in statuses
        assert statuses[-1] == "SUCCEEDED"
    finally:
        db.close()


# ---------------- AC-12 (rubric): Part-0.3 规范一致性（客观代理断言） ----------------

def test_ac12_part03_compliance(client, assets_dir):
    r = client.post("/api/datasets", json={"dataset_name": "sc", "preset_scenario": "core_scenario"})
    dsv_id = r.json()["dataset"]["dataset_version_id"]
    _poll(client, r.json()["task"]["task_id"])
    db = _session()
    try:
        m = db.query(MetricRecord).filter_by(dataset_version_id=dsv_id).first()
        # ID 前缀
        assert m.record_id.startswith("mrec_")
        assert m.entity_id.startswith("ent_")
        assert m.dataset_version_id.startswith("dsv_")
        # 时间统一 UTC：SQLite 回读会剥离 tzinfo（MySQL 保留），故校验 UTC 值域
        times = [r[0] for r in db.query(MetricRecord.event_time).filter_by(dataset_version_id=dsv_id).all()]
        assert min(times).replace(tzinfo=None) == datetime(2026, 1, 15, 10, 0)
        assert max(times).replace(tzinfo=None) == datetime(2026, 1, 15, 10, 14)
        # 来源可追溯
        assert m.source_id is not None
        # 原始/标准化分层：原始时间保留在 attributes
        assert (m.attributes or {}).get("source_timestamp_raw") is not None
        # 字段 snake_case
        cols = [c["name"] for c in inspect(db.bind).get_columns("metric_records")]
        assert all(c == c.lower() for c in cols)
        # 真值表独立存在
        assert "ground_truth_labels" in inspect(db.bind).get_table_names()
    finally:
        db.close()


# ---------------- AC-13: 真实数据集（RCAEval）单 case 接入 ----------------

def test_ac13_rcaeval_tiny(rcaeval_tiny_dir):
    case_meta = json.loads((rcaeval_tiny_dir / "case_meta.json").read_text(encoding="utf-8"))
    db = _session()
    try:
        dsv = _make_dsv(db, "rcaeval-tiny")
        summary = ingest_rcaeval_case(db, dsv.dataset_version_id, str(rcaeval_tiny_dir), case_meta)
        # 宽→长熔化：3 时间点 × 4 指标列 = 12
        assert summary["metrics"] == 12
        assert _count(db, MetricRecord, dsv.dataset_version_id) == 12
        # entity_id 来自列名前缀，metric_name 来自后缀
        em = db.query(EntityMapping).filter_by(
            source_id=dsv.dataset_version_id, external_entity_id="checkoutservice"
        ).first()
        assert em is not None
        cpu = (
            db.query(MetricRecord)
            .filter_by(dataset_version_id=dsv.dataset_version_id, entity_id=em.entity_id, metric_name="cpu")
            .first()
        )
        assert cpu is not None
        # 连字符服务名不被误拆：frontend-external_workload → service=frontend-external, metric=workload
        em2 = db.query(EntityMapping).filter_by(
            source_id=dsv.dataset_version_id, external_entity_id="frontend-external"
        ).first()
        assert em2 is not None
        assert (
            db.query(MetricRecord)
            .filter_by(dataset_version_id=dsv.dataset_version_id, entity_id=em2.entity_id, metric_name="workload")
            .first()
            is not None
        )
        # logs/traces 异构列归一入库
        assert summary["logs"] == 3 and summary["spans"] == 3
        assert _count(db, LogRecord, dsv.dataset_version_id) == 3
        assert _count(db, SpanRecord, dsv.dataset_version_id) == 3
        # 真值表含 root_cause_service=checkoutservice
        gt = (
            db.query(GroundTruthLabel)
            .filter_by(dataset_version_id=dsv.dataset_version_id, label_value="checkoutservice")
            .first()
        )
        assert gt is not None and gt.label_type == "ROOT_CAUSE"
        # 真值表与 MetricRecord 无外键耦合
        fks = inspect(db.bind).get_foreign_keys("ground_truth_labels")
        assert not any(fk.get("referred_table") == "metric_records" for fk in fks)
    finally:
        db.close()


# ---------------- AC-14 (rubric): 格式鲁棒性（同一标准化层容纳真实与合成） ----------------

def test_ac14_format_robustness(assets_dir, rcaeval_tiny_dir):
    db = _session()
    try:
        # 合成：core_scenario metrics.csv（长表，显式 entity_id 列）
        dsv1 = _make_dsv(db, "syn-long")
        r1 = EntityResolver(db, dsv1.dataset_version_id, source_id=dsv1.dataset_version_id)
        sz.ingest_metrics(db, r1, dsv1.dataset_version_id, "b1", parse_csv(assets_dir / "datasets/core_scenario/metrics.csv"))
        assert _count(db, MetricRecord, dsv1.dataset_version_id) == 300
        # 真实：rcaeval_tiny metrics.csv（宽表，time + <service>_<metric>）
        dsv2 = _make_dsv(db, "real-wide")
        r2 = EntityResolver(db, dsv2.dataset_version_id, source_id=dsv2.dataset_version_id)
        sz.ingest_metrics(db, r2, dsv2.dataset_version_id, "b2", parse_csv(rcaeval_tiny_dir / "metrics.csv"))
        assert _count(db, MetricRecord, dsv2.dataset_version_id) == 12
        db.commit()
    finally:
        db.close()
    # 布局识别在核心层（modules/data_processing/），不在 Adapter
    assert hasattr(layout, "is_wide_metrics") and hasattr(layout, "melt_wide_metrics")
    assert "data_processing" in layout.__file__
    # Adapter 仅做文件探测与调度，不硬编码列集合
    import inspect as _inspect

    from aiops_platform.modules.data_ingestion import preset_adapter

    src = _inspect.getsource(preset_adapter.ingest_rcaeval_case)
    assert "_find_file" in src and "ingest_metrics" in src
