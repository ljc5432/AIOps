"""Stage 4 Task 2：持久化模型注册 / 建表 / Qdrant collection 幂等 / 不回归。

对应 TR-2.1 / TR-2.2 / TR-2.3。全部离线（sqlite 内存库 + Qdrant stub），
不依赖真实 Qdrant 进程。
"""
from aiops_platform.config import get_settings
from aiops_platform.db.base import Base
from aiops_platform.db.models_diagnosis import DiagnosisRun
from aiops_platform.db.models_knowledge import KnowledgeDocument
from aiops_platform.db.session import get_session_factory
from aiops_platform.modules.knowledge.collection import ensure_collection


class _StubQdrant:
    """记录调用的 Qdrant 客户端 stub，避免测试依赖真实 Qdrant。"""

    def __init__(self, exists: bool = False):
        self._exists = exists
        self.create_calls: list[dict] = []
        self.exists_calls: list[str] = []

    def collection_exists(self, name: str) -> bool:
        self.exists_calls.append(name)
        return self._exists

    def create_collection(self, collection_name: str = None, vectors_config=None, **kwargs):
        self.create_calls.append({"collection_name": collection_name, "vectors_config": vectors_config})
        return True


def test_stage4_tables_registered():
    """TR-2.1：knowledge_documents / diagnosis_runs 已注册到 metadata 并可建表。"""
    tables = Base.metadata.tables
    assert "knowledge_documents" in tables
    assert "diagnosis_runs" in tables


def test_knowledge_document_roundtrip():
    """TR-2.1：KnowledgeDocument 插入回读，字段齐全且 JSON 往返不丢结构。"""
    db = get_session_factory()()
    try:
        doc = KnowledgeDocument(
            title="数据库连接池耗尽排查手册",
            source="runbook.md",
            doc_type="markdown",
            chunk_count=3,
            content_hash="abc123",
            attributes={"tags": ["database", "connection-pool"]},
        )
        db.add(doc)
        db.flush()
        doc_id = doc.doc_id
        assert doc_id.startswith("kdoc_")

        got = db.get(KnowledgeDocument, doc_id)
        assert got.title == "数据库连接池耗尽排查手册"
        assert got.source == "runbook.md"
        assert got.doc_type == "markdown"
        assert got.chunk_count == 3
        assert got.content_hash == "abc123"
        assert got.attributes == {"tags": ["database", "connection-pool"]}
        assert got.created_at is not None
    finally:
        db.close()


def test_diagnosis_run_roundtrip():
    """TR-2.1：DiagnosisRun 插入回读，report / tool_calls JSON 往返不丢结构。"""
    db = get_session_factory()()
    try:
        run = DiagnosisRun(
            task_id="task_x",
            correlation_run_id="crun_x",
            status="SUCCEEDED",
            business_result_code="NO_RELEVANT_KNOWLEDGE",
            report={"summary": "demo", "facts": [{"entity": "payment-db"}]},
            tool_calls=[{"tool": "search_knowledge", "input": {"q": "db pool"}, "output": []}],
            error_summary=None,
        )
        db.add(run)
        db.flush()
        diag_id = run.diagnosis_run_id
        assert diag_id.startswith("diag_")

        got = db.get(DiagnosisRun, diag_id)
        assert got.correlation_run_id == "crun_x"
        assert got.task_id == "task_x"
        assert got.status == "SUCCEEDED"
        assert got.business_result_code == "NO_RELEVANT_KNOWLEDGE"
        assert got.report == {"summary": "demo", "facts": [{"entity": "payment-db"}]}
        assert got.tool_calls == [{"tool": "search_knowledge", "input": {"q": "db pool"}, "output": []}]
    finally:
        db.close()


def test_ensure_collection_idempotent_and_dim_matches_embedding():
    """TR-2.2：首次创建写入向量维度；已存在时跳过不重复创建。"""
    settings = get_settings()

    # 首次：不存在 → 创建一次，size == embedding_dim，距离为 Cosine
    stub = _StubQdrant(exists=False)
    created = ensure_collection(stub, settings.qdrant_collection, settings.embedding_dim)
    assert created is True
    assert len(stub.create_calls) == 1
    assert stub.create_calls[0]["collection_name"] == settings.qdrant_collection
    assert stub.create_calls[0]["vectors_config"].size == settings.embedding_dim
    assert settings.embedding_dim == 512  # 与 bge-small-zh-v1.5 输出维度一致
    assert stub.create_calls[0]["vectors_config"].distance.value == "Cosine"

    # 二次：已存在 → 跳过创建（幂等）
    stub2 = _StubQdrant(exists=True)
    created2 = ensure_collection(stub2, settings.qdrant_collection, settings.embedding_dim)
    assert created2 is False
    assert stub2.create_calls == []


def test_m1_m4_tables_not_regressed():
    """TR-2.3：既有 M1-M4 表仍在 metadata 中，导入与建表不受影响。"""
    expected = {
        "task_runs", "task_events",
        "dataset_versions", "metric_records",
        "detection_runs", "detection_results",
        "correlation_runs", "anomaly_events", "root_cause_candidates",
        # Stage 4 新表也应在场
        "knowledge_documents", "diagnosis_runs",
    }
    present = set(Base.metadata.tables.keys())
    missing = expected - present
    assert not missing, f"表缺失: {missing}"
