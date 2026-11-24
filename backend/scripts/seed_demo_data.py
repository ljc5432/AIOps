"""Stage 5 演示数据 seed：导入预置数据集（core_scenario + RCAEval 子集）+ 构建拓扑 + 知识库 runbooks。

幂等：以 source_id / doc source 查重，重复执行不产生重复记录或重复向量。
容器内由 docker-compose 的 seed 服务调用（command: python scripts/seed_demo_data.py），
也可本地手动执行（需本地 MySQL / Redis / Qdrant 可达）。

运行（本地）::

    cd backend
    .venv\\Scripts\\python.exe scripts\\seed_demo_data.py

本脚本位于 tests/ 之外，不被默认 pytest 收集。
"""
from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

from sqlalchemy import select

_HERE = Path(__file__).resolve()
_BACKEND = _HERE.parents[1]
# 保证无论从哪个 cwd 运行都能 import aiops_platform（backend 为包根）
sys.path.insert(0, str(_BACKEND))

from aiops_platform.config import get_settings  # noqa: E402
from aiops_platform.core.enums import TaskStatus, TaskType  # noqa: E402
from aiops_platform.core.ids import new_id  # noqa: E402
from aiops_platform.db.models import TaskEvent, TaskRun  # noqa: E402
from aiops_platform.db.models_data import DatasetVersion  # noqa: E402
from aiops_platform.db.models_knowledge import KnowledgeDocument  # noqa: E402
from aiops_platform.db.session import get_session_factory, init_db  # noqa: E402
from aiops_platform.modules.knowledge import build_chunks, normalize_text  # noqa: E402
from aiops_platform.modules.knowledge.collection import get_qdrant_client  # noqa: E402
from aiops_platform.modules.knowledge.embeddings import get_embedder  # noqa: E402
from aiops_platform.modules.knowledge.store import QdrantVectorStore  # noqa: E402
from aiops_platform.modules.knowledge.types import EmbeddedChunk  # noqa: E402
from aiops_platform.tasks.ingestion import run_data_ingestion, run_graph_build  # noqa: E402

RUNBOOKS_DIR = _BACKEND / "data" / "knowledge" / "runbooks"


def _create_pending_task(db, task_type: str, input_refs: dict, dsv_id: str | None = None) -> str:
    """创建 PENDING 任务记录（不投递 Celery），供本进程同步调用 run_* 执行。"""
    task_id = new_id("task")
    task = TaskRun(
        task_id=task_id,
        task_type=task_type,
        status=TaskStatus.PENDING.value,
        input_refs=input_refs,
        dataset_version_id=dsv_id,
        correlation_id=new_id("corr"),
    )
    db.add(task)
    db.add(TaskEvent(task_id=task_id, to_status=TaskStatus.PENDING.value, reason="seed 创建"))
    db.commit()
    return task_id


def seed_dataset(db) -> str:
    """导入预置数据集 core_scenario 并构建服务拓扑图（幂等）。"""
    existing = db.scalar(select(DatasetVersion).where(DatasetVersion.source_id == "core_scenario"))
    if existing:
        print(f"[seed] core_scenario 已存在 ({existing.dataset_version_id})，跳过数据导入")
        return existing.dataset_version_id

    dsv = DatasetVersion(
        dataset_name="core_scenario",
        version="v1",
        source_type="preset",
        source_id="core_scenario",
    )
    db.add(dsv)
    db.commit()
    db.refresh(dsv)
    print(f"[seed] 创建数据集版本 {dsv.dataset_version_id}，开始导入 core_scenario...")

    tid = _create_pending_task(
        db,
        TaskType.DATA_INGESTION.value,
        {"dataset_version_id": dsv.dataset_version_id, "source": "preset_core"},
        dsv.dataset_version_id,
    )
    res = run_data_ingestion(tid)  # 进程内同步执行（execute_managed_task 用独立 session）
    print(f"[seed] 数据导入完成: {res}")

    gid = _create_pending_task(
        db,
        TaskType.GRAPH_BUILD.value,
        {"dataset_version_id": dsv.dataset_version_id},
        dsv.dataset_version_id,
    )
    gres = run_graph_build(gid)
    print(f"[seed] 图构建完成: {gres}")
    return dsv.dataset_version_id


def seed_rcaeval(db) -> list[str]:
    """导入 rcaeval/ 下的真实标注子集（每个 case 一条数据集版本，幂等）。"""
    base = Path(get_settings().preset_dataset_dir)
    if not base.is_absolute():
        base = _BACKEND / base
    root = base / "rcaeval"
    if not root.exists():
        print("[seed] 未找到 rcaeval 数据目录，跳过")
        return []

    ids: list[str] = []
    for case_dir in sorted(p for p in root.iterdir() if p.is_dir()):
        meta_path = case_dir / "case_meta.json"
        if not meta_path.exists():
            continue
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        name = (
            f"RCAEval {meta.get('dataset', '')} "
            f"{meta.get('root_cause_service', '')} {meta.get('fault', '')}"
        ).strip()
        # 兼容 API 导入（source_id 统一为 rcaeval）与 seed 导入（source_id 带 case）
        existing = db.scalar(
            select(DatasetVersion).where(
                DatasetVersion.source_type == "rcaeval",
                DatasetVersion.dataset_name == name,
            )
        )
        if existing:
            print(f"[seed] {case_dir.name} 已存在 ({existing.dataset_version_id})，跳过")
            ids.append(existing.dataset_version_id)
            continue

        dsv = DatasetVersion(
            dataset_name=name,
            version=case_dir.name,
            source_type="rcaeval",
            source_id=f"rcaeval:{case_dir.name}",
        )
        db.add(dsv)
        db.commit()
        db.refresh(dsv)
        tid = _create_pending_task(
            db,
            TaskType.DATA_INGESTION.value,
            {
                "dataset_version_id": dsv.dataset_version_id,
                "source": "preset_rcaeval",
                "case_dir": str(case_dir),
                "case_meta": meta,
            },
            dsv.dataset_version_id,
        )
        res = run_data_ingestion(tid)
        print(f"[seed] {case_dir.name} 导入完成: {res}")
        ids.append(dsv.dataset_version_id)
    return ids


def seed_knowledge(db, store, embedder) -> int:
    """导入知识库 runbooks 语料（幂等：按 source 查重）。"""
    settings = get_settings()
    count = 0
    for md in sorted(RUNBOOKS_DIR.glob("*.md")):
        if db.scalar(select(KnowledgeDocument).where(KnowledgeDocument.source == md.name)):
            print(f"[seed] 知识 {md.name} 已存在，跳过")
            continue
        content = normalize_text(md.read_text(encoding="utf-8"))
        if not content:
            continue
        doc = KnowledgeDocument(
            title=md.stem,
            source=md.name,
            doc_type="markdown",
            chunk_count=0,
            content_hash=hashlib.sha256(content.encode("utf-8")).hexdigest(),
        )
        db.add(doc)
        db.flush()  # 先拿 doc_id，保证 chunk 来源可追溯
        chunks = build_chunks(
            doc.doc_id,
            content,
            source=md.name,
            chunk_size=settings.chunk_size,
            chunk_overlap=settings.chunk_overlap,
        )
        vecs = embedder.embed([c.text for c in chunks])
        embedded = [
            EmbeddedChunk(
                doc_id=c.doc_id,
                chunk_index=c.chunk_index,
                text=c.text,
                vector=v,
                source=c.source,
            )
            for c, v in zip(chunks, vecs)
        ]
        store.upsert(embedded)
        doc.chunk_count = len(embedded)
        db.commit()
        count += 1
        print(f"[seed] 导入知识 {md.name}: {len(embedded)} chunks")
    return count


def main() -> int:
    init_db()  # 容器首次启动：建表
    db = get_session_factory()()
    try:
        dsv_id = seed_dataset(db)
        rcaeval_ids = seed_rcaeval(db)
        qdrant = get_qdrant_client()
        store = QdrantVectorStore(client=qdrant)  # 构造时幂等建集合
        embedder = get_embedder()
        n = seed_knowledge(db, store, embedder)
        print(
            f"[seed] DONE: dataset={dsv_id}, rcaeval={rcaeval_ids}, "
            f"knowledge_docs={n}, vectors={store.count()}"
        )
        return 0
    except Exception as e:  # noqa: BLE001
        print(f"[seed] FAIL: {type(e).__name__}: {e}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    sys.exit(main())
