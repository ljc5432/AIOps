"""Stage 6 Task 1：GET /api/datasets/{dsv_id}/entities 只读端点测试（TR-1.1）。

离线：内存 sqlite + Celery eager，直接灌入 DatasetVersion / EntityMapping 行，断言 200/字段
与作用域隔离、空集返回空列表、不存在 dsv 返回 404。
"""
from aiops_platform.core.ids import new_id
from aiops_platform.db.models_data import DatasetVersion, EntityMapping
from aiops_platform.db.session import get_session_factory


def _session():
    return get_session_factory()()


def _make_dsv(db, name="test-ds") -> str:
    dsv = DatasetVersion(dataset_version_id=new_id("dsv"), dataset_name=name, source_type="test")
    db.add(dsv)
    db.commit()
    db.refresh(dsv)
    return dsv.dataset_version_id


def _add_mapping(db, dsv_id: str, external_id: str, ent_type: str | None = None) -> str:
    ent = new_id("ent")
    db.add(
        EntityMapping(
            entity_id=ent,
            source_id=dsv_id,
            source_namespace="test",
            external_entity_type=ent_type,
            external_entity_id=external_id,
        )
    )
    db.commit()
    return ent


# ---------- TR-1.1：存在 dsv 返回 200，items 字段齐全且按 source_id 作用域隔离 ----------

def test_entities_returns_mappings_scoped_to_dataset(client):
    db = _session()
    try:
        dsv1 = _make_dsv(db, "ds-1")
        dsv2 = _make_dsv(db, "ds-2")
        ent_a = _add_mapping(db, dsv1, "svc-a", "service")
        _add_mapping(db, dsv1, "db-a", "database")
        _add_mapping(db, dsv2, "svc-b", "service")  # 属另一数据集，不应泄漏
    finally:
        db.close()

    r = client.get(f"/api/datasets/{dsv1}/entities")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    external_to_item = {it["external_entity_id"]: it for it in body["items"]}
    assert set(external_to_item) == {"svc-a", "db-a"}

    item = external_to_item["svc-a"]
    # 字段齐全：entity_id / external_entity_id / entity_type / source_id
    assert item["entity_id"] == ent_a
    assert item["external_entity_id"] == "svc-a"
    assert item["entity_type"] == "service"
    assert item["source_id"] == dsv1

    db_item = external_to_item["db-a"]
    assert db_item["entity_type"] == "database"
    assert db_item["source_id"] == dsv1

    # 另一数据集的映射不泄漏
    r2 = client.get(f"/api/datasets/{dsv2}/entities")
    assert r2.status_code == 200
    body2 = r2.json()
    assert body2["total"] == 1
    assert body2["items"][0]["external_entity_id"] == "svc-b"
    assert body2["items"][0]["source_id"] == dsv2


# ---------- 空数据集：返回空列表不报错 ----------

def test_entities_empty_dataset_returns_empty_list(client):
    db = _session()
    try:
        dsv_id = _make_dsv(db, "ds-empty")
    finally:
        db.close()

    r = client.get(f"/api/datasets/{dsv_id}/entities")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["total"] == 0
    assert body["items"] == []


# ---------- 不存在 dsv：走统一 404 ----------

def test_entities_nonexistent_dataset_returns_404(client):
    r = client.get("/api/datasets/dsv_nonexistent/entities")
    assert r.status_code == 404
    err = r.json()["error"]
    assert err["error_code"] == "DATASET_NOT_FOUND"
    assert err["error_category"] == "VALIDATION_ERROR"
