"""API Pydantic schema。"""
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator


class TaskCreateRequest(BaseModel):
    task_type: str = "SAMPLE"
    input: dict | None = None


class TaskEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    attempt: int
    from_status: str | None = None
    to_status: str
    reason: str | None = None
    occurred_at: datetime


class TaskRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    task_id: str
    task_type: str
    status: str
    business_result_code: str | None = None
    input_refs: dict | None = None
    output_refs: dict | None = None
    attempt_count: int = 0
    progress: int = 0
    current_stage: str | None = None
    error_summary: str | None = None
    correlation_id: str | None = None
    created_at: datetime
    queued_at: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    updated_at: datetime
    events: list[TaskEventOut] = Field(default_factory=list)


class TaskListOut(BaseModel):
    total: int
    items: list[TaskRunOut]


# ---------------- Stage 1: 数据集与标准化数据 ----------------

class DatasetCreateRequest(BaseModel):
    dataset_name: str = Field(min_length=1, max_length=128)
    version: str | None = None
    source_type: str | None = None
    # 预置场景：core_scenario / rcaeval；为空表示纯登记（不自动导入）
    preset_scenario: str | None = None
    # rcaeval 专用：case 目录与真值元信息
    case_dir: str | None = None
    case_meta: dict | None = None
    auto_ingest: bool = True


class DatasetVersionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    dataset_version_id: str
    dataset_name: str
    version: str | None = None
    source_type: str | None = None
    source_id: str | None = None
    content_hash: str | None = None
    created_at: datetime


class DatasetListOut(BaseModel):
    total: int
    items: list[DatasetVersionOut]


class DatasetTaskResponse(BaseModel):
    dataset: DatasetVersionOut
    task: TaskRunOut | None


class QualityIssueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    batch_id: str | None = None
    issue_code: str
    severity: str | None = None
    row_number: int | None = None
    message: str | None = None
    details: dict | None = None


class BatchSummaryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    batch_id: str
    file_name: str | None = None
    format: str | None = None
    record_count: int
    quality_status: str | None = None
    quality_summary: dict | None = None


class QualityReportOut(BaseModel):
    dataset_version_id: str
    batches: list[BatchSummaryOut]
    issues: list[QualityIssueOut]
    summary: dict


class MetricRecordOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    record_id: str
    event_time: datetime
    entity_id: str
    metric_name: str
    metric_value: float | None = None
    metric_unit: str | None = None
    metric_type: str | None = None
    instance_id: str | None = None
    attributes: dict | None = None


class MetricListOut(BaseModel):
    total: int
    items: list[MetricRecordOut]


class EntityMappingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    entity_id: str
    external_entity_id: str
    entity_type: str | None = Field(default=None, validation_alias="external_entity_type")
    source_id: str


class EntityMappingListOut(BaseModel):
    total: int
    items: list[EntityMappingOut]


class GraphNodeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    entity_id: str | None = None
    node_type: str | None = None
    attributes: dict | None = None


class GraphEdgeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    source_node_id: str | None = None
    target_node_id: str | None = None
    edge_type: str | None = None
    relation_id: str | None = None
    attributes: dict | None = None


class GraphSnapshotOut(BaseModel):
    graph_snapshot_id: str
    graph_type: str
    node_count: int
    edge_count: int
    window_start: datetime | None = None
    window_end: datetime | None = None
    created_at: datetime
    nodes: list[GraphNodeOut]
    edges: list[GraphEdgeOut]


# ---------------- Stage 2: 异常检测 ----------------

class DetectorOut(BaseModel):
    detector_key: str
    version: str
    name: str
    detector_type: str | None = None
    description: str | None = None
    default_config: dict | None = None


class DetectionRunCreate(BaseModel):
    dataset_version_id: str
    detector_key: str | None = None  # 缺省 statistical_zscore
    config: dict | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None


class DetectionRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    detection_run_id: str
    task_id: str | None = None
    dataset_version_id: str | None = None
    detector_version_id: str | None = None
    detector_key: str | None = None
    config: dict | None = None
    window_start: datetime | None = None
    window_end: datetime | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result_summary: dict | None = None
    created_at: datetime


class DetectionRunListOut(BaseModel):
    total: int
    items: list[DetectionRunOut]


class DetectionResultOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    detection_result_id: str
    detection_run_id: str
    detector_version_id: str | None = None
    subject_type: str
    subject_id: str
    subject_name: str | None = None
    start_time: datetime
    end_time: datetime
    raw_score: float | None = None
    anomaly_score: float | None = None
    predicted_label: str | None = None
    source_refs: dict | None = None
    attributes: dict | None = None


class DetectionResultListOut(BaseModel):
    total: int
    items: list[DetectionResultOut]


# ---------------- Stage 3: 异常关联与根因候选分析 ----------------

class CorrelationRunCreate(BaseModel):
    detection_run_id: str


class CorrelationRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    correlation_run_id: str
    task_id: str | None = None
    detection_run_id: str
    dataset_version_id: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result_summary: dict | None = None
    created_at: datetime


class CorrelationRunListOut(BaseModel):
    total: int
    items: list[CorrelationRunOut]


class AnomalyEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    anomaly_event_id: str
    correlation_run_id: str
    event_start: datetime
    event_end: datetime
    participant_entities: list[str]
    participant_names: list[str] = Field(default_factory=list)
    severity: str | None = None
    time_relation: dict | None = None
    source_refs: dict | None = None


class RootCauseCandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    root_cause_candidate_id: str
    correlation_run_id: str
    rank: int
    score: float
    entity_id: str
    entity_name: str | None = None
    evidence: list[dict]
    uncertainty: str | None = None

    @field_validator("evidence", mode="before")
    @classmethod
    def _normalize_evidence(cls, value: object) -> list[dict]:
        """兼容历史/异常写入：evidence 条目可能是纯字符串或缺字段，统一规整为 dict，
        避免单条坏数据导致整个详情接口 500（defensive，AC-8 不悬空 + 不崩页）。"""
        if not isinstance(value, list):
            return []
        normalized: list[dict] = []
        for item in value:
            if isinstance(item, dict):
                ev = dict(item)
                ev.setdefault("type", "unknown")
                ev.setdefault("summary", "")
                ev.setdefault("ref", None)
                normalized.append(ev)
            elif isinstance(item, str):
                normalized.append({"type": "unknown", "summary": item, "ref": None})
            # 其他类型（None / 数字等）直接丢弃，不让坏数据阻断响应
        return normalized


class CorrelationRunDetailOut(BaseModel):
    run: CorrelationRunOut
    events: list[AnomalyEventOut]
    candidates: list[RootCauseCandidateOut]


# ---------------- Stage 4: 知识库与智能诊断 ----------------

class KnowledgeDocumentCreate(BaseModel):
    title: str | None = None
    content: str
    source: str | None = None
    doc_type: str = "markdown"


class KnowledgeDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    doc_id: str
    title: str
    source: str | None = None
    doc_type: str
    chunk_count: int = 0
    content_hash: str | None = None
    attributes: dict | None = None
    created_at: datetime


class KnowledgeDocumentListOut(BaseModel):
    total: int
    items: list[KnowledgeDocumentOut]


class KnowledgeSearchHit(BaseModel):
    text: str
    score: float
    doc_id: str
    source: str | None = None
    chunk_index: int | None = None


class KnowledgeSearchOut(BaseModel):
    query: str
    total: int
    hits: list[KnowledgeSearchHit]


class DiagnosisRunCreate(BaseModel):
    correlation_run_id: str


class DiagnosisRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    diagnosis_run_id: str
    task_id: str | None = None
    correlation_run_id: str
    status: str
    business_result_code: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime


class DiagnosisRunListOut(BaseModel):
    total: int
    items: list[DiagnosisRunOut]


class DiagnosisRunDetailOut(BaseModel):
    run: DiagnosisRunOut
    report: dict | None = None
    tool_calls: list[dict] = Field(default_factory=list)


class ConversationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    conversation_id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListOut(BaseModel):
    total: int
    items: list[ConversationOut]


class ChatReference(BaseModel):
    text: str
    score: float
    doc_id: str
    source: str | None = None
    chunk_index: int | None = None


class ConversationMessageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    conversation_id: str
    role: str
    content: str
    references: list[ChatReference] | None = None
    feedback: str | None = None  # up / down，来自 chat_feedback 表
    created_at: datetime


class ConversationMessageListOut(BaseModel):
    total: int
    items: list[ConversationMessageOut]


class ChatMessageCreate(BaseModel):
    content: str


class ChatFeedbackIn(BaseModel):
    rating: str = Field(pattern="^(up|down)$")


# ---------------- 评价与可视化（离线评价结果只读） ----------------

class DetectionEvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    evaluation_id: str
    detection_run_id: str
    match_grain: str | None = None
    label_source: str | None = None
    metrics: dict | None = None
    created_at: datetime


class CorrelationEvaluationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    evaluation_id: str
    correlation_run_id: str
    label_source: str | None = None
    metrics: dict | None = None
    created_at: datetime


class DetectionHeatmapOut(BaseModel):
    """检测运行的主体 × 时间异常分数矩阵（供热力/银河带图直接消费）。"""

    detection_run_id: str
    entities: list[str] = Field(default_factory=list)  # 外部实体名，按字典序
    entity_ids: list[str] = Field(default_factory=list)  # 对应内部 ent_
    times: list[datetime] = Field(default_factory=list)  # 升序，分钟粒度
    values: list[list[float | None]] = Field(default_factory=list)  # entities × times
    labels: list[list[str | None]] = Field(default_factory=list)  # 同维度 predicted_label


class OverviewKpiOut(BaseModel):
    key: str
    label: str
    value: float | int | None = None
    unit: str | None = None
    hint: str | None = None


class OverviewLatestOut(BaseModel):
    detection: DetectionRunOut | None = None
    correlation: CorrelationRunOut | None = None
    diagnosis: DiagnosisRunOut | None = None


class OverviewSummaryOut(BaseModel):
    dataset: DatasetVersionOut | None = None
    counts: dict[str, int] = Field(default_factory=dict)
    kpis: list[OverviewKpiOut] = Field(default_factory=list)
    latest: OverviewLatestOut = Field(default_factory=OverviewLatestOut)
    detection_evaluation: DetectionEvaluationOut | None = None
    correlation_evaluation: CorrelationEvaluationOut | None = None
