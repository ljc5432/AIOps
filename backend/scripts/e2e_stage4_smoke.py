"""Stage 4 Task 7 / Task 9.4 端到端冒烟：真实本地 embedding + 真实 Qdrant + 诊断全链路。

运行（PowerShell）::

    cd backend
    .venv\\Scripts\\python.exe scripts\\e2e_stage4_smoke.py

前置：Qdrant 可达（默认 http://localhost:6333，docker compose 的 rp-qdrant）。
可选：设置环境变量 LLM_API_KEY 后走 live DeepSeek（TR-7.3）；未设置则以 mock LLM 通过（不阻塞）。

本脚本位于 tests/ 之外，不被默认 pytest 收集 —— 保证离线 pytest 无需 Qdrant 也全绿（NFR-1）。
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
from datetime import timedelta
from pathlib import Path

# ---- 在导入 aiops_platform 之前固定配置：临时 sqlite + 独立 smoke 集合 ----
_HERE = Path(__file__).resolve()
_BACKEND = _HERE.parents[1]
_DB_PATH = _BACKEND / "data" / "e2e_smoke.db"
SMOKE_COLLECTION = "aiops_knowledge_smoke"
RUNBOOKS_DIR = _BACKEND / "data" / "knowledge" / "runbooks"

os.environ["DATABASE_URL"] = f"sqlite:///{_DB_PATH.as_posix()}"
os.environ["QDRANT_COLLECTION"] = SMOKE_COLLECTION
# 主机侧冒烟强制 IPv4 127.0.0.1：本机 [::1]:6333 上有代理监听会把 localhost 解析导到 502，
# docker-compose 部署时后端在容器内走服务名 qdrant，不受影响。
os.environ["QDRANT_URL"] = "http://127.0.0.1:6333"
if _DB_PATH.exists():
    _DB_PATH.unlink()
# 保证无论从哪个 cwd 运行都能 import aiops_platform（backend 为包根）
sys.path.insert(0, str(_BACKEND))

# 业务导入（必须在 env 设置之后，确保 settings / engine 读取到覆盖值）
from aiops_platform.config import get_settings  # noqa: E402
from aiops_platform.core.time import utcnow  # noqa: E402
from aiops_platform.db.models_correlation import (  # noqa: E402
    AnomalyEvent,
    CorrelationRun,
    RootCauseCandidate,
)
from aiops_platform.db.models_data import (  # noqa: E402
    DatasetVersion,
    Entity,
    EntityMapping,
    GraphEdge,
    GraphSnapshot,
    MetricRecord,
)
from aiops_platform.db.models_detection import DetectionResult, DetectionRun  # noqa: E402
from aiops_platform.db.models_knowledge import KnowledgeDocument  # noqa: E402
from aiops_platform.db.session import get_session_factory, init_db  # noqa: E402
from aiops_platform.modules.diagnosis import (  # noqa: E402
    AC7_FIELDS,
    MockLLM,
    OpenAICompatibleLLM,
    run_diagnosis,
)
from aiops_platform.modules.knowledge import build_chunks, normalize_text  # noqa: E402
from aiops_platform.modules.knowledge.collection import get_qdrant_client  # noqa: E402
from aiops_platform.modules.knowledge.embeddings import get_embedder  # noqa: E402
from aiops_platform.modules.knowledge.store import QdrantVectorStore  # noqa: E402
from aiops_platform.modules.knowledge.types import EmbeddedChunk  # noqa: E402


def _seed_correlation_run(db) -> str:
    """core 风格关联运行：order→payment→payment-db，top 候选 payment-db。"""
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
                evidence=[
                    {
                        "type": "metric",
                        "summary": f"{ext_id} 异常分数高",
                        "ref": None,
                    }
                ],
                uncertainty="medium",
            )
        )
    db.commit()
    return crun.correlation_run_id


def _import_corpus(db, store, embedder) -> dict:
    """镜像 knowledge API 的导入逻辑：解析→切分→真实 bge 嵌入→写 Qdrant + DB 元信息。"""
    settings = get_settings()
    imported: dict[str, dict] = {}
    for md in sorted(RUNBOOKS_DIR.glob("*.md")):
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
            EmbeddedChunk(doc_id=c.doc_id, chunk_index=c.chunk_index, text=c.text, vector=v, source=c.source)
            for c, v in zip(chunks, vecs)
        ]
        store.upsert(embedded)
        doc.chunk_count = len(embedded)
        db.commit()
        imported[md.stem] = {"doc_id": doc.doc_id, "chunk_count": len(embedded), "file": md.name}
    return imported


def _check(cond: bool, msg: str) -> None:
    if not cond:
        raise AssertionError(msg)


def main() -> int:
    evidence: dict = {
        "collection": SMOKE_COLLECTION,
        "db_path": str(_DB_PATH),
        "runbooks_dir": str(RUNBOOKS_DIR),
        "qdrant_url": get_settings().qdrant_url,
        "embedding_model": get_settings().embedding_model,
    }

    init_db()
    qdrant = get_qdrant_client()
    # 干净起点：删除残留 smoke 集合（不存在则忽略）
    try:
        qdrant.delete_collection(SMOKE_COLLECTION)
    except Exception:
        pass

    store = QdrantVectorStore(client=qdrant, collection_name=SMOKE_COLLECTION)
    embedder = get_embedder()  # 真实本地 bge-small-zh-v1.5

    db = get_session_factory()()
    try:
        crun_id = _seed_correlation_run(db)
        evidence["correlation_run_id"] = crun_id

        # ---- 导入语料（真实 embedding + 真实 Qdrant） ----
        imported = _import_corpus(db, store, embedder)
        evidence["imported"] = imported
        evidence["vector_count"] = store.count()
        _check(store.count() > 0, "向量库为空，导入失败")
        _check(len(imported) >= 5, f"应导入 ≥5 篇手册，实际 {len(imported)}")

        # ---- TR-7.1：针对演示场景的查询命中对应主题知识 ----
        q = "payment-db 连接池耗尽，连接数打满，应用获取连接超时怎么办"
        qvec = embedder.embed([q])[0]
        hits = store.search(qvec, top_k=5)
        evidence["query"] = q
        evidence["top_hits"] = [
            {"doc_id": h.doc_id, "source": h.source, "score": round(h.score, 4)} for h in hits
        ]
        pool_doc = imported["db_connection_pool_exhaustion"]["doc_id"]
        redis_doc = imported["cache_stampede_and_redis_saturation"]["doc_id"]
        _check(bool(hits), "检索无结果")
        _check(hits[0].doc_id == pool_doc, f"top1 应为连接池手册({pool_doc})，实际 {hits[0].doc_id}")
        score_map = {h.doc_id: h.score for h in hits}
        _check(
            score_map.get(pool_doc, -1) > score_map.get(redis_doc, -1),
            "连接池主题分数应高于无关的缓存击穿主题",
        )
        evidence["tr_7_1"] = "PASS"

        # ---- TR-7.2：mock LLM 下端到端诊断产出结构完整、引用可追溯的报告 ----
        final = run_diagnosis(crun_id, db, store, MockLLM(), embedder)
        _check(not final.get("error"), f"诊断图失败: {final.get('error')}")
        report = final["report"]
        _check(report is not None, "报告为空")
        missing = [f for f in AC7_FIELDS if f not in report]
        _check(not missing, f"报告缺 AC-7 字段: {missing}")
        for ev in report["evidence"]:
            _check(ev.get("ref_id"), f"证据缺 ref_id: {ev}")
        evidence["report_keys"] = sorted(report.keys())
        evidence["top_candidate"] = report["candidates"][0].get("entity_name") if report["candidates"] else None
        evidence["evidence_count"] = len(report["evidence"])
        evidence["report_excerpt"] = json.dumps(report, ensure_ascii=False, default=str)[:800]
        evidence["tr_7_2"] = "PASS"

        # ---- TR-7.3：配置了 DeepSeek key 走 live，否则以 mock 通过（不阻塞） ----
        settings = get_settings()
        if settings.llm_api_key:
            evidence["llm_mode"] = "live"
            live = run_diagnosis(crun_id, db, store, OpenAICompatibleLLM(), embedder)
            _check(not live.get("error"), f"live LLM 诊断失败: {live.get('error')}")
            reasoning = (live.get("report") or {}).get("reasoning")
            _check(bool(reasoning), "live LLM 未产出 reasoning")
            evidence["tr_7_3"] = "PASS (live DeepSeek)"
            evidence["live_reasoning_excerpt"] = str(reasoning)[:300]
        else:
            evidence["llm_mode"] = "mock"
            evidence["tr_7_3"] = "PASS (mock — LLM_API_KEY 未设置，不阻塞)"
    finally:
        db.close()
        # 清理：删除 smoke 集合与临时库，保持环境干净（幂等可重复运行）
        try:
            qdrant.delete_collection(SMOKE_COLLECTION)
        except Exception:
            pass
        if _DB_PATH.exists():
            try:
                _DB_PATH.unlink()
            except Exception:
                pass

    print("=" * 64)
    print("STAGE 4 E2E SMOKE — COMPLETION EVIDENCE (Task 7 / TR-9.4)")
    print("=" * 64)
    print(json.dumps(evidence, ensure_ascii=False, indent=2))
    print("-" * 64)
    print("RESULT: ALL CHECKS PASSED")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as exc:
        print(f"RESULT: FAIL — {exc}", file=sys.stderr)
        sys.exit(1)
