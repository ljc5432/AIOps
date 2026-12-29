"""预置数据集 Adapter：core_scenario（合成基线）与 RCAEval（真实格式）。

来源差异收敛于各自的文件读取；metrics 统一走 standardizer 的布局识别 + 质量 + 写入路径。
"""
import json
from pathlib import Path

from sqlalchemy.orm import Session

from ...db.session import persist

from ...db.models_data import IngestionBatch
from ..data_processing.entity_resolver import EntityResolver
from ..data_processing.parsers import parse_csv, parse_file, parse_jsonl
from ..data_processing import standardizer as sz


def _read_json(path):
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f)


def _find_file(directory: Path, prefix: str) -> Path | None:
    for ext in ("parquet", "csv", "json", "jsonl"):
        p = directory / f"{prefix}.{ext}"
        if p.exists():
            return p
    return None


def _make_batch(db: Session, dataset_version_id: str, file_name: str, fmt: str) -> IngestionBatch:
    batch = IngestionBatch(
        dataset_version_id=dataset_version_id,
        file_name=file_name,
        format=fmt,
        record_count=0,
        quality_status="OK",
        quality_summary={},
    )
    db.add(batch)
    db.flush()
    return batch


def ingest_core_scenario(db: Session, dataset_version_id: str, base_dir: str | Path) -> dict:
    base = Path(base_dir)
    resolver = EntityResolver(db, dataset_version_id, source_id=dataset_version_id)

    # 1. inventory 先建实体（保证 entity_type 正确，如 payment-db = DATABASE）
    inv = _read_json(base / "service_inventory.json")
    sz.ingest_inventory(db, resolver, inv.get("entities", []))

    # 2. metrics（含质量检查）
    batch = _make_batch(db, dataset_version_id, "core_scenario/metrics.csv", "preset")
    mres = sz.ingest_metrics(db, resolver, dataset_version_id, batch.batch_id, parse_csv(base / "metrics.csv"))
    batch.record_count = mres["count"]
    batch.quality_status = mres["disposition"]
    batch.quality_summary = mres["quality"]["summary"]

    # 3. logs / traces / events
    log_count = sz.ingest_logs(db, resolver, dataset_version_id, batch.batch_id, parse_jsonl(base / "logs.jsonl"))
    span_count = sz.ingest_spans(db, resolver, dataset_version_id, batch.batch_id, parse_jsonl(base / "traces.jsonl"))
    event_count = sz.ingest_events(db, resolver, dataset_version_id, batch.batch_id, parse_csv(base / "events.csv"))

    # 4. topology
    topo = _read_json(base / "topology.json")
    rel_count = sz.ingest_topology(db, resolver, dataset_version_id, topo.get("edges", []))

    persist(db)
    return {
        "dataset_version_id": dataset_version_id,
        "batch_id": batch.batch_id,
        "metrics": mres["count"],
        "logs": log_count,
        "spans": span_count,
        "events": event_count,
        "relations": rel_count,
        "disposition": mres["disposition"],
    }


def ingest_rcaeval_case(
    db: Session,
    dataset_version_id: str,
    case_dir: str | Path,
    case_meta: dict | None = None,
) -> dict:
    case_dir = Path(case_dir)
    resolver = EntityResolver(db, dataset_version_id, source_id=dataset_version_id)
    batch = _make_batch(db, dataset_version_id, case_dir.name, "preset_rcaeval")

    metrics_count = 0
    mp = _find_file(case_dir, "metrics")
    if mp:
        mres = sz.ingest_metrics(db, resolver, dataset_version_id, batch.batch_id, parse_file(mp))
        metrics_count = mres["count"]
        batch.record_count = mres["count"]
        batch.quality_status = mres["disposition"]
        batch.quality_summary = mres["quality"]["summary"]

    log_count = 0
    lp = _find_file(case_dir, "logs")
    if lp:
        log_count = sz.ingest_logs(db, resolver, dataset_version_id, batch.batch_id, parse_file(lp))

    span_count = 0
    tp = _find_file(case_dir, "traces")
    if tp:
        span_count = sz.ingest_spans(db, resolver, dataset_version_id, batch.batch_id, parse_file(tp))

    # 拓扑（可选：由 traces 派生，节点先注册保证实体类型/名称正确）
    rel_count = 0
    topo_path = case_dir / "topology.json"
    if topo_path.exists():
        topo = _read_json(topo_path)
        for node in topo.get("nodes", []):
            resolver.register(
                external_id=node.get("id"),
                entity_type=node.get("entity_type") or "SERVICE",
                entity_name=node.get("name") or node.get("id"),
                instance_id=node.get("instance_id"),
                host_id=node.get("host_id"),
            )
        rel_count = sz.ingest_topology(db, resolver, dataset_version_id, topo.get("edges", []))

    # 真值标签（与特征表隔离）
    gt_count = 0
    if case_meta:
        labels = []
        if case_meta.get("root_cause_service"):
            labels.append({"label_type": "ROOT_CAUSE", "root_cause_service": case_meta["root_cause_service"], "label_value": case_meta["root_cause_service"]})
        if case_meta.get("fault"):
            labels.append({"label_type": "FAULT", "label_value": case_meta["fault"]})
        if case_meta.get("inject_time") is not None:
            labels.append({"label_type": "INJECT_TIME", "inject_time": case_meta["inject_time"]})
        gt_count = sz.write_ground_truth(db, resolver, dataset_version_id, labels)

    persist(db)
    return {
        "dataset_version_id": dataset_version_id,
        "batch_id": batch.batch_id,
        "metrics": metrics_count,
        "logs": log_count,
        "spans": span_count,
        "relations": rel_count,
        "ground_truth": gt_count,
        "disposition": batch.quality_status,
    }
