"""Stage 1 任务：数据导入（DATA_INGESTION）与按需图构建（GRAPH_BUILD）。"""
from pathlib import Path

from sqlalchemy.orm import Session

from ..config import get_settings
from ..core.enums import BusinessResultCode
from ..db.models import TaskRun
from ..db.models_data import IngestionBatch
from ..modules.data_ingestion.preset_adapter import ingest_core_scenario, ingest_rcaeval_case
from ..modules.data_processing import standardizer as sz
from ..modules.data_processing.entity_resolver import EntityResolver
from ..modules.data_processing.graph_builder import build_service_topology
from ..modules.data_processing.parsers import parse_file
from .base import execute_managed_task
from .celery_app import celery_app


def _backend_root() -> Path:
    import aiops_platform
    return Path(aiops_platform.__file__).resolve().parent.parent


def _resolve_preset_core_dir(input_refs: dict) -> Path:
    base = input_refs.get("base_dir")
    if base:
        return Path(base) / "core_scenario"
    settings = get_settings()
    preset_dir = Path(settings.preset_dataset_dir)
    if not preset_dir.is_absolute():
        preset_dir = _backend_root() / preset_dir
    return preset_dir / "core_scenario"


def _disposition_to_code(disposition: str) -> str:
    if disposition == "BLOCKED":
        return BusinessResultCode.IMPORT_BLOCKED_OR_NEEDS_MAPPING.value
    if disposition == "PARTIAL":
        return BusinessResultCode.PARTIAL_DATA_PROCESSED.value
    return BusinessResultCode.INGESTION_COMPLETE.value


def _ingest_upload(db: Session, dataset_version_id: str, file_path: str, fmt: str | None) -> dict:
    resolver = EntityResolver(db, dataset_version_id, source_id=dataset_version_id)
    batch = IngestionBatch(
        dataset_version_id=dataset_version_id,
        file_name=Path(file_path).name,
        format=fmt,
        record_count=0,
        quality_status="OK",
        quality_summary={},
    )
    db.add(batch)
    db.flush()
    records = parse_file(file_path, fmt)
    mres = sz.ingest_metrics(db, resolver, dataset_version_id, batch.batch_id, records)
    batch.record_count = mres["count"]
    batch.quality_status = mres["disposition"]
    batch.quality_summary = mres["quality"]["summary"]
    db.commit()
    return {"batch_id": batch.batch_id, "count": mres["count"], "disposition": mres["disposition"]}


def _ingestion_business(db: Session, task: TaskRun) -> tuple[str, dict]:
    refs = task.input_refs or {}
    dsv = refs.get("dataset_version_id")
    source = refs.get("source")
    if not dsv:
        raise ValueError("input_refs 缺少 dataset_version_id")

    if source == "preset_core":
        summary = ingest_core_scenario(db, dsv, str(_resolve_preset_core_dir(refs)))
    elif source == "preset_rcaeval":
        case_dir = refs.get("case_dir")
        if not case_dir:
            raise ValueError("preset_rcaeval 缺少 case_dir")
        summary = ingest_rcaeval_case(db, dsv, case_dir, refs.get("case_meta"))
    else:  # upload
        file_path = refs.get("file_path")
        if not file_path:
            raise ValueError("upload 缺少 file_path")
        up = _ingest_upload(db, dsv, file_path, refs.get("format"))
        summary = {
            "dataset_version_id": dsv,
            "batch_id": up["batch_id"],
            "metrics": up["count"],
            "disposition": up["disposition"],
        }
    code = _disposition_to_code(summary.get("disposition", "OK"))
    return code, summary


def _graph_business(db: Session, task: TaskRun) -> tuple[str, dict]:
    refs = task.input_refs or {}
    dsv = refs.get("dataset_version_id")
    if not dsv:
        raise ValueError("input_refs 缺少 dataset_version_id")
    snapshot = build_service_topology(db, dsv)
    if snapshot is None:
        return BusinessResultCode.GRAPH_NOT_APPLICABLE.value, {
            "dataset_version_id": dsv,
            "graph_applicable": False,
        }
    return BusinessResultCode.GRAPH_BUILT.value, {
        "dataset_version_id": dsv,
        "graph_snapshot_id": snapshot.graph_snapshot_id,
        "node_count": snapshot.node_count,
        "edge_count": snapshot.edge_count,
    }


@celery_app.task(name="ingestion.run_data_ingestion")
def run_data_ingestion(task_id: str) -> dict:
    return execute_managed_task(task_id, _ingestion_business)


@celery_app.task(name="ingestion.run_graph_build")
def run_graph_build(task_id: str) -> dict:
    return execute_managed_task(task_id, _graph_business)
