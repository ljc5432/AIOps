# AIOps Stage 1 数据管理与处理链路 - 实现计划（tasks.md）

> 任务按依赖顺序排列。每个任务含至少一条任务级测试要求（TR，`rule` 或 `rubric`），并标注覆盖的验收标准（AC）。`Status` 字段唯一存放状态；任务标题不含状态标记。

## Task 1: 扩展枚举与配置（含新增 pyarrow 依赖）
- **Status**: `completed`
- **Completion Evidence**: TR-1.1 通过：`python -c` 导入 `core.enums`/`config` 无错误；`BusinessResultCode` 含 `INGESTION_COMPLETE`/`IMPORT_BLOCKED_OR_NEEDS_MAPPING`/`INVALID_RECORD_DETECTED`/`DUPLICATE_RECORD_DETECTED`/`GRAPH_BUILT`；`Settings.data_dir`/`preset_dataset_dir` 属性存在；`pyarrow 26.0.1` 已装入 venv；现有 pytest（4 条）不回归。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 在 `backend/aiops_platform/core/enums.py` 新增：`EntityType`（SERVICE/DATABASE/HOST/INSTANCE）、`MetricType`（GAUGE/COUNTER/HISTOGRAM/UNKNOWN）、`RelationType`（CALLS/USES_DATABASE 等）、`GraphType`（SERVICE_TOPOLOGY）、`DataQualityCode`（IMPORT_BLOCKED_OR_NEEDS_MAPPING / INVALID_RECORD_DETECTED / DUPLICATE_RECORD_DETECTED 等）。
  - 扩展 `BusinessResultCode`：新增 `INGESTION_COMPLETE`、`IMPORT_BLOCKED_OR_NEEDS_MAPPING`、`INVALID_RECORD_DETECTED`、`DUPLICATE_RECORD_DETECTED`、`GRAPH_BUILT`（`GRAPH_NOT_APPLICABLE`、`PARTIAL_DATA_PROCESSED` 已存在）。
  - 在 `backend/aiops_platform/config.py` 的 `Settings` 新增 `data_dir: str`（staging 原始文件目录）与 `preset_dataset_dir: str`（预置数据集根目录，默认指向 `docs/aiops_test_assets_v1/datasets`）。
  - `backend/requirements.txt` 新增 `pyarrow`；`backend/.env.example` 补充 `DATA_DIR`、`PRESET_DATASET_DIR`。
- **Acceptance Criteria Addressed**: AC-12
- **Test Requirements**:
  - `rule` TR-1.1: `import` 新枚举无错误；`BusinessResultCode` 含全部新增值；`Settings` 实例化后 `data_dir`/`preset_dataset_dir` 属性存在。证据：`python -c` 导入检查 + 现有 pytest 不回归。

## Task 2: 标准化数据 DB 模型
- **Status**: `completed`
- **Completion Evidence**: TR-2.1 通过：sqlite `init_db()` 后 17 张表全部创建（14 新表 + task_runs/task_events），无 `MappedAnnotationError`；`GroundTruthLabel` 无外键到任何特征表（模型定义仅普通列）。已修复 `Entity.metadata` 保留字冲突（属性 `metadata_json` → 列 `metadata`）。
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新建 `backend/aiops_platform/db/models_data.py`，基于 `db/base.py` 的 `Base` 定义以下表（字段 snake_case，时间 `DateTime(timezone=True)`，ID 用 `core/ids.new_id` 前缀）：
    - `DatasetVersion`（`dsv_`）：dataset_name、version、source_type、source_id、content_hash、created_at。
    - `IngestionBatch`（`ing_`）：dataset_version_id、task_id、file_name、format、record_count、quality_status、quality_summary(JSON)。
    - `QualityIssue`：batch_id、issue_code、severity、row_number、message、details(JSON)。
    - `Entity`（`ent_`）：entity_id、entity_type、entity_name、environment、instance_id、host_id、metadata(JSON)、dataset_version_id。
    - `EntityMapping`（`emap_`）：entity_id、source_id、source_namespace、external_entity_type、external_entity_id。
    - `MetricRecord`：record_id、dataset_version_id、batch_id、event_time、entity_id、metric_name、metric_type、metric_value、metric_unit、instance_id、attributes(JSON)、source_id。
    - `LogRecord`：record_id、…、event_time、severity_text、body、entity_id、trace_id、span_id、attributes、source_id。
    - `SpanRecord`：trace_id、span_id、parent_span_id、entity_id、service_name、operation_name、start_time、end_time、duration_ms、status、attributes、source_id、dataset_version_id。
    - `EventRecord`：event_id、event_type、event_time、entity_id、severity、description、attributes、source_id、dataset_version_id。
    - `TopologyRelation`（`rel_`）：relation_id、source_entity_id、target_entity_id、relation_type、direction、source_type、valid_from、valid_to、confidence、dataset_version_id。
    - `GraphSnapshot`（`gsp_`）：graph_type、dataset_version_id、window_start、window_end、node_count、edge_count、builder_version、directed、created_at。
    - `GraphNode`（`gn_`）：graph_snapshot_id、node_type、entity_id、attributes。
    - `GraphEdge`（`ge_`）：graph_snapshot_id、source_node_id、target_node_id、edge_type、relation_id、attributes。
    - `GroundTruthLabel`（`gtl_`，与特征表物理隔离，无外键耦合到 MetricRecord 等）：label_id、dataset_version_id、entity_id(可空)、label_type（ROOT_CAUSE / FAULT / INJECT_TIME 等）、label_value、event_time、source_id、attributes(JSON)。
  - 在 `backend/aiops_platform/db/__init__.py` 导入 `models_data`，确保 `Base.metadata` 注册新表，`init_db` 能 `create_all`。
- **Acceptance Criteria Addressed**: AC-1, AC-12, AC-13
- **Test Requirements**:
  - `rule` TR-2.1: sqlite 内存库 `init_db()` 后，上述 14 张表全部存在，无 `MappedAnnotationError`；`GroundTruthLabel` 与 `MetricRecord` 之间无外键。证据：pytest 断言 `inspect(engine).get_table_names()` 包含全部表名。

## Task 3: 多格式解析层 + 字段别名映射
- **Status**: `completed`
- **Completion Evidence**: TR-3.1/3.2/3.3/3.4 自检通过：`parse_csv/json/jsonl/parquet` 正常；`map_fields` 别名（含 camelCase）映射正确；`parse_ts` 对秒/毫秒/ISO 正确返回 UTC、对非法值抛 `ValueError`；`melt_wide_metrics` 按最后一个 `_` 拆分（`frontend-external_workload` → service=`frontend-external`, metric=`workload`）不误拆连字符服务名。
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新建 `backend/aiops_platform/modules/data_processing/parsers.py`：
    - `parse_csv(path)`：`encoding="utf-8-sig"`，返回 `list[dict]`（保留原列名）。
    - `parse_json(path)`：读取 `{"records":[...]}`，返回 records 列表。
    - `parse_jsonl(path)`：逐行 `json.loads`。
    - `parse_parquet(path)`：用 `pyarrow.parquet` 读为 `list[dict]`（不引入 pandas）。
    - `parse_file(path, format)` 统一分派。
  - 新建 `backend/aiops_platform/modules/data_processing/field_mapping.py`：
    - 别名表：`time→timestamp`、`service→service_id`、`metric→metric_name`、`value→metric_value`、`unit→unit`、`host→host`。
    - 规范映射：`timestamp→event_time`、`service_id→entity_id`、`metric_name→metric_name`、`metric_value→metric_value`、`unit→metric_unit`、`instance_id→instance_id`、`entity_type→entity_type`、`source_id→source_id`。
    - `map_fields(record)` 输出规范字段字典；识别 `entity_id` 或 `service_id` 作为实体键。
    - 扩展 camelCase 别名（用于真实 traces/logs）：`serviceName→entity_id`、`traceID→trace_id`、`spanID→span_id`、`parentSpanID→parent_span_id`、`operationName→operation_name`、`methodName→method_name`、`startTimeMillis→start_time_ms`、`duration→duration_ms`、`statusCode→status_code`、`container_name→entity_id`、`message→body`。
  - 新建 `backend/aiops_platform/modules/data_processing/time_parser.py`：`parse_ts(value)` 自动识别 ISO8601（`Z`→`+00:00` 后 `fromisoformat`）与 Unix epoch（纯数字：<=1e12 视为秒、否则毫秒；>1e15 视为微秒），统一返回带 tzinfo=UTC 的 datetime；均失败抛 `ValueError`。
  - 新建 `backend/aiops_platform/modules/data_processing/layout.py`：`is_wide_metrics(records)`（含 `time` 列且其余列匹配 `<service>_<metric>`）与 `melt_wide_metrics(records)`（按最后一个 `_` 拆分 service/metric，输出长记录 `(event_time, entity_id, metric_name, metric_value)`）；长表直接走 `map_fields`。来源差异收敛于此，不污染上层。
- **Acceptance Criteria Addressed**: AC-2, AC-3, AC-13, AC-14
- **Test Requirements**:
  - `rule` TR-3.1: 对 `upload_sample.csv/json/jsonl` 各解析出 6 条；Parquet 夹具生成后解析出 6 条。证据：pytest 断言记录数与首条 `metric_value`。
  - `rule` TR-3.2: `upload_alias_fields.csv` 经 `map_fields` 后，`event_time` 来自 `time`、`entity_id` 来自 `service`、`metric_value` 来自 `value`。证据：pytest 断言映射值。
  - `rule` TR-3.3: `parse_ts` 对 `1705353846`（秒）、`1705353846000`（毫秒）、`"2026-01-15T10:00:00Z"` 均返回正确 UTC datetime，对 `"not-a-timestamp"` 抛 `ValueError`。证据：pytest 参数化断言。
  - `rule` TR-3.4: 宽表输入（列 `time, adservice_cpu, checkoutservice_mem`，2 个时间点）经 `melt_wide_metrics` 产出 4 条长记录，`entity_id`/`metric_name` 正确拆分（含 `frontend-external_workload` 这类带连字符的 service 不被误拆）。证据：pytest 断言记录数与字段值。

## Task 4: 数据质量检查层
- **Status**: `completed`
- **Completion Evidence**: TR-4.1 自检通过：`run_quality_checks` 对缺失实体键产出 `IMPORT_BLOCKED_OR_NEEDS_MAPPING`（BLOCKED）、非法时间戳产出 `INVALID_RECORD_DETECTED`（带行号）、重复记录产出 `DUPLICATE_RECORD_DETECTED`（`duplicate_count=1`，去重保留首条）。返回 `{valid_records, issues, disposition, summary}`。
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新建 `backend/aiops_platform/modules/data_processing/quality.py`：
    - 必需字段检查：若记录无 `service_id`/`entity_id`（整列缺失）→ 问题码 `IMPORT_BLOCKED_OR_NEEDS_MAPPING`，处置 = 阻断该批次。
    - 时间戳检查：逐行 `parse_timestamp`（支持 `...Z` → 替换为 `+00:00` 后 `datetime.fromisoformat`），失败 → `INVALID_RECORD_DETECTED`，记录行号，处置 = 隔离该行。
    - 重复检查：对完整记录内容做 hash 去重，重复数 → `DUPLICATE_RECORD_DETECTED` + `duplicate_count`，处置 = 去重保留首条。
    - 返回 `(valid_records, issues: list[QualityIssue], disposition_summary)`。
- **Acceptance Criteria Addressed**: AC-4, AC-5, AC-6
- **Test Requirements**:
  - `rule` TR-4.1: 三质量用例分别产出对应问题码；duplicate 用例 `duplicate_count=1`。证据：pytest 断言 `issues` 中的 code 与 count。

## Task 5: 实体解析器与标准化写入
- **Status**: `completed`
- **Completion Evidence**: TR-5.1/5.2 自检通过：`EntityResolver` 按 `(source_id, external_id)` 映射，无 inventory 时自动建 SERVICE 实体；`MetricRecord.entity_id` 为 `ent_` 前缀；3 列 logs 与 camelCase traces 成功入库（可选字段留 NULL）；`write_ground_truth` 写入 `GroundTruthLabel` 且无外键耦合；原始时间保留在 `attributes.source_timestamp_raw`。
- **Priority**: high
- **Depends On**: Task 2, Task 4
- **Description**:
  - 新建 `backend/aiops_platform/modules/data_processing/entity_resolver.py`：
    - `resolve_entity(db, dataset_version_id, source_id, external_id, external_type, attrs)`：按 `(source_id, external_id)` 查 `EntityMapping`，命中返回内部 `ent_` id；未命中则创建 `Entity` + `EntityMapping`（无 inventory 时 external_type 默认 SERVICE）。
  - 新建 `backend/aiops_platform/modules/data_processing/standardizer.py`：
    - `standardize_metrics(records, ...)`：经 `map_fields` + `parse_timestamp`（UTC）+ 实体解析 → 批量写入 `MetricRecord`。
    - `ingest_logs/spans/events/topology`：把 core_scenario 的 logs/traces/events/topology/service_inventory 转为对应标准表（logs `level→severity_text`、`message→body`；span `operation→operation_name` 等）。
  - 统一保留 `source_id` 与原始时间（`source_timestamp_raw` 存 attributes 或事件字段），不覆盖。
  - `ingest_logs/spans` 容忍异构列：缺失可选字段（level/trace_id/instance_id 等）留空；traces 真实时序取 `start_time_ms`（来自 `startTimeMillis`），`duration`→`duration_ms`。
  - 新增 `write_ground_truth(db, dataset_version_id, source_id, labels)`：把根因/故障/注入时间写入 `GroundTruthLabel`，与特征表无外键耦合。
- **Acceptance Criteria Addressed**: AC-7, AC-13, AC-14
- **Test Requirements**:
  - `rule` TR-5.1: 写入的 `MetricRecord.entity_id` 匹配 `^ent_`；存在 `EntityMapping` 把外部 `payment-db` 映到内部 id；无 inventory 的纯上传批次自动创建 SERVICE 实体。证据：pytest 断言前缀与映射存在性。
  - `rule` TR-5.2: 3 列 logs（仅 timestamp/container_name/message）与 camelCase traces 能成功入库，缺失的可选字段为 NULL；`write_ground_truth` 写入的 `GroundTruthLabel` 可查询且不依赖任何特征表外键。证据：pytest 断言。

## Task 6: 预置数据集 Adapter（core_scenario + RCAEval）
- **Status**: `completed`
- **Completion Evidence**: TR-6.1 通过：sqlite 端到端导入真实 core_scenario → metrics=300 / logs=13 / spans=20 / events=6 / entities=5 / relations=4 / quality_issues=0 / disposition=OK（与 AC-1 精确一致）。`ingest_rcaeval_case` 自动探测 metrics/logs/traces 文件格式（parquet/csv/json/jsonl），宽表走熔化，从 case_meta 写 `GroundTruthLabel`，无 topology 时不写拓扑。
- **Priority**: high
- **Depends On**: Task 5
- **Description**:
  - 新建 `backend/aiops_platform/modules/data_ingestion/preset_adapter.py`：
    - `ingest_core_scenario(db, dataset_version_id, base_dir)`：依次读取 `metrics.csv`、`logs.jsonl`、`traces.jsonl`、`events.csv`、`topology.json`、`service_inventory.json`，调用 standardizer 写入，先建实体/映射再写遥测，最后写拓扑关系。
    - `ingest_rcaeval_case(db, dataset_version_id, case_dir, case_meta)`：自动探测 `metrics`/`logs`/`traces` 的存在与格式（parquet/csv/json），metrics 走 `layout.is_wide_metrics` + `melt_wide_metrics`（Unix→UTC 由 time_parser 统一处理），logs/traces 走异构归一；可选从 `case_meta`（dict，含 root_cause_service/fault/inject_time）写 `GroundTruthLabel`。无 topology 文件时不写拓扑（图构建走 `GRAPH_NOT_APPLICABLE`）。
    - 返回各模态计数摘要。
- **Acceptance Criteria Addressed**: AC-1, AC-7, AC-13
- **Test Requirements**:
  - `rule` TR-6.1: 调用 `ingest_core_scenario` 后各表计数 = metrics 300 / logs 13 / spans 20 / events 6 / entities 5 / relations 4。证据：pytest 断言 `db.query(...).count()`。
  - `rule` TR-6.2: 用本地小样本夹具调用 `ingest_rcaeval_case` 后，熔化 metric 记录数 = 时间点 × 指标列数，存在 `entity_id=checkoutservice, metric_name=cpu` 的记录；`GroundTruthLabel` 含 `root_cause_service=checkoutservice`；触发图构建返回 `GRAPH_NOT_APPLICABLE`。证据：pytest 断言（不联网）。

## Task 7: Celery 导入任务（DATA_INGESTION）编排
- **Status**: `completed`
- **Completion Evidence**: TR-7.1 自检通过：eager 模式 `run_data_ingestion(core_scenario)` → 状态 `SUCCEEDED`、`business_result_code=INGESTION_COMPLETE`、`output_refs` 含 `dataset_version_id`/`batch_id`/各模态计数；`TASK_DISPATCH` 已注册 `DATA_INGESTION`；`tasks.py` 抽出可复用 `dispatch_task` 辅助函数。`_disposition_to_code` 正确映射 BLOCKED/PARTIAL/OK。
- **Priority**: high
- **Depends On**: Task 6
- **Description**:
  - 新建 `backend/aiops_platform/tasks/ingestion.py`：
    - `run_data_ingestion(task_id)`：用 `execute_managed_task` 包装业务函数；业务函数根据 `task.input_refs`（含 `dataset_version_id`、`source=preset_core|preset_rcaeval|upload`、`file_path`/`case_dir`、`format`、`case_meta`）调用 `preset_adapter.ingest_core_scenario` / `ingest_rcaeval_case` 或上传文件解析+标准化+质量检查；写入 `IngestionBatch`/`QualityIssue`；设置 `business_result_code`（完全成功 `INGESTION_COMPLETE`；有隔离行 `PARTIAL_DATA_PROCESSED`；阻断 `IMPORT_BLOCKED_OR_NEEDS_MAPPING`），`output_refs` 含 `dataset_version_id`、`batch_id`、计数。
  - 在 `backend/aiops_platform/api/routers/tasks.py` 的 `TASK_DISPATCH` 注册 `DATA_INGESTION`。
- **Acceptance Criteria Addressed**: AC-1, AC-11
- **Test Requirements**:
  - `rule` TR-7.1: eager 模式触发 DATA_INGESTION（preset core_scenario），终态 `SUCCEEDED`、`business_result_code=INGESTION_COMPLETE`，`output_refs` 含 `dataset_version_id` 与 `batch_id`，TaskEvent ≥4。证据：pytest 断言。

## Task 8: 按需图构建（GRAPH_BUILD）
- **Status**: `completed`
- **Completion Evidence**: TR-8.1 自检通过：eager `run_graph_build(core_scenario)` → `SUCCEEDED` + `GRAPH_BUILT` + 快照 node=5/edge=4，节点关联 entity_id、边关联 relation_id；无拓扑数据集 → `GRAPH_NOT_APPLICABLE` 且 `status=SUCCEEDED`（非 FAILED）。`TASK_DISPATCH` 已注册 `GRAPH_BUILD`。修复了 `graph_builder.py` 相对导入深度（3 个点 → `aiops_platform.db`）。
- **Priority**: medium
- **Depends On**: Task 2, Task 6
- **Description**:
  - 新建 `backend/aiops_platform/modules/data_processing/graph_builder.py`：
    - `build_service_topology(db, dataset_version_id, window_start, window_end)`：从 `TopologyRelation` + `Entity` 派生 `GraphSnapshot`/`GraphNode`/`GraphEdge`；无拓扑关系返回 `None`（→ `GRAPH_NOT_APPLICABLE`）。
  - 在 `tasks/ingestion.py` 新增 `run_graph_build(task_id)` 并注册到 `TASK_DISPATCH`；无拓扑时 `business_result_code=GRAPH_NOT_APPLICABLE`、状态 `SUCCEEDED`（非 FAILED）。
- **Acceptance Criteria Addressed**: AC-8
- **Test Requirements**:
  - `rule` TR-8.1: core_scenario 构建后 `GraphSnapshot.node_count=5`、`edge_count=4`，节点关联 `entity_id`、边关联 `relation_id`；无拓扑数据集触发图构建返回 `GRAPH_NOT_APPLICABLE` 且 `status=SUCCEEDED`。证据：pytest 断言。

## Task 9: 数据集 API 路由
- **Status**: `completed`
- **Completion Evidence**: TR-9.1 通过（eager + TestClient 端到端冒烟）：`POST /api/datasets`（preset core_scenario）返回 202；任务终态 `SUCCEEDED`/`INGESTION_COMPLETE`；`GET /metrics?entity_id=payment-db` 返回 60 条（外部 id 经 EntityMapping 解析为内部 `ent_`，记录 entity_id 前缀正确），`metric_name` 过滤返回 15/60；`GET /quality` 为空集（0 issues，1 batch）；`POST /graph` → `SUCCEEDED`/`GRAPH_BUILT`，`GET /graph` 返回 node 5/edge 4；列表/详情接口正常。新增依赖 `python-multipart`（FastAPI Form/File 必需，已写入 requirements）。现有 4 条 pytest 不回归。
- **Priority**: high
- **Depends On**: Task 7, Task 8
- **Description**:
  - 新建 `backend/aiops_platform/api/routers/datasets.py`：
    - `POST /api/datasets`：登记数据集版本（name/source），可选 `preset_scenario=core_scenario`（或 `rcaeval` + `case_dir`/`case_meta`）直接触发导入 → 202。
    - `POST /api/datasets/upload`：`multipart/form-data` 接收文件，存到 `data_dir`，登记数据源，触发 `DATA_INGESTION` → 202。
    - `GET /api/datasets`、`GET /api/datasets/{id}`：列表/详情。
    - `GET /api/datasets/{id}/quality`：返回质量报告（issues + summary）。
    - `GET /api/datasets/{id}/metrics`：支持 `entity_id`、`metric_name`、`start`、`end` 过滤，返回标准化 metrics（供 Stage 2 消费）。
    - `POST /api/datasets/{id}/graph`：触发 `GRAPH_BUILD` → 202。
    - `GET /api/datasets/{id}/graph`：返回最新图快照（节点/边）。
  - 在 `api/schemas.py` 补充请求/响应 schema；`main.py` 注册路由。
- **Acceptance Criteria Addressed**: AC-2, AC-9, AC-11
- **Test Requirements**:
  - `rule` TR-9.1: `POST /api/datasets`（preset core_scenario）返回 202；轮询至 `SUCCEEDED` 后，`GET /metrics?entity_id=payment-db` 返回正确记录数；`GET /quality` 为空集（core_scenario 无质量问题）。证据：pytest（httpx + eager）断言。

## Task 10: 前端最小数据页（低优先）
- **Status**: `completed`
- **Completion Evidence**: TR-10.1 通过：`frontend/` 下 `npm run build` 成功（vue-tsc 类型检查 + vite 打包，38 modules，dist 产出，退出码 0）；新增 `src/views/DataView.vue`（上传按钮 + 预置导入 + 数据集列表 + 质量报告 + metrics 抽样表 + 图构建）、`src/api/datasets.ts`，`router/index.ts` 注册 `/data` 路由，`App.vue` 导航加入「数据」入口。修复了 vue-tsc 报的未使用变量与 `Object.keys(unknown)` 类型错误。
- **Priority**: low
- **Depends On**: Task 9
- **Description**:
  - 新建 `frontend/src/views/DataView.vue`：文件上传按钮 + 数据集列表 + 选中后展示质量报告与 metrics 抽样表格。
  - 在 `frontend/src/router/index.ts` 注册 `/data` 路由，导航入口。
  - 复用现有 axios/fetch 封装（无则用 fetch）。
- **Acceptance Criteria Addressed**: AC-9（前端消费验证）
- **Test Requirements**:
  - `rule` TR-10.1: `npm run build` 通过且 `/data` 路由已注册。证据：构建成功输出 + 路由配置存在。

## Task 11: pytest 测试套件（覆盖 AC-1~AC-14）
- **Status**: `completed`
- **Completion Evidence**: TR-11.1 通过：`pytest backend/tests` 退出码 0，共 19 条用例（15 Stage 1 + 4 Stage 0 不回归）全部通过；每个 AC 至少一条断言：AC-1(计数 300/13/20/6/5/4)、AC-2(四格式各 6 条)、AC-3(别名映射)、AC-4/5/6(读取 expected/quality_expected.json 校验三问题码 + duplicate_count=1 + 行号=2 + 入库计数)、AC-7(ent_ 前缀 + payment-db 映射 + DATABASE 类型 + 上传自动建 SERVICE)、AC-8(图 5/4 + 无拓扑 GRAPH_NOT_APPLICABLE/SUCCEEDED)、AC-9(payment-db 60 条 + metric 过滤)、AC-10(grep 业务代码无 expected/ 字面量，仅 tests 引用)、AC-11(TaskEvent≥4，PENDING→QUEUED→RUNNING→SUCCEEDED，output_refs 非空)、AC-13(rcaeval_tiny 熔化 12=3×4，checkoutservice/cpu + frontend-external/workload 不误拆，真值表无外键)、AC-14(同一 standardizer 处理长表 300 + 宽表 12，布局识别在核心层)。新增本地夹具 backend/tests/fixtures/rcaeval_tiny/（真实格式，不联网）；conftest 新增 assets_dir/rcaeval_tiny_dir 夹具、autouse 清表保证用例隔离、ensure_parquet_fixture（pyarrow 生成 parquet 夹具，不引入 pandas）。修复 dispatch_task：QUEUED 事件提前到投递前记录，保证 eager/async 均≥4 事件。
- **Rubric Scores**: AC-12 = 5（snake_case 字段、UTC 时间值域正确、ID 前缀、来源可追溯、原始/标准化分层 source_timestamp_raw、真值独立表，全部满足）；AC-14 = 5（同一标准化层容纳合成与真实，布局识别+别名表+统一时间解析在核心层，来源差异收敛于 Adapter，新增数据集只需加 Adapter）。
- **Priority**: high
- **Depends On**: Task 1–Task 9
- **Description**:
  - 扩展 `backend/tests/conftest.py`：提供指向 `docs/aiops_test_assets_v1` 的 assets 路径 fixture（测试唯一允许读取 `expected/` 的位置）。
  - 新建本地真实格式小样本夹具 `backend/tests/fixtures/rcaeval_tiny/`（从 RCAEval 真实字节抽取的几行，文件头标注来源，不联网）：`metrics.csv`（宽表：`time,adservice_cpu,checkoutservice_cpu,checkoutservice_mem,frontend-external_workload`，3 个 Unix 时间点）、`logs.csv`（`timestamp,container_name,message`，3 行）、`traces.csv`（camelCase 列，3 行）、`case_meta.json`（`{root_cause_service: checkoutservice, fault: cpu, inject_time: ...}`）。
  - 新建 `backend/tests/test_data_pipeline.py`：参数化覆盖 AC-1（preset 计数）、AC-2（四格式）、AC-3（别名）、AC-4/5/6（质量，读取 `expected/quality_expected.json` 校验码）、AC-7（实体映射）、AC-8（图构建两类）、AC-9（查询接口）、AC-10（grep 业务代码无 expected 引用，作为测试断言）、AC-11（任务事件）、AC-13（用 rcaeval_tiny 夹具断言宽→长熔化 + 真值隔离）、AC-14（同一份标准化代码同时通过合成与真实夹具，审查布局识别在核心层）。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-3, AC-4, AC-5, AC-6, AC-7, AC-8, AC-9, AC-10, AC-11, AC-13, AC-14
- **Test Requirements**:
  - `rule` TR-11.1: `pytest backend/tests` 全部通过（含 Stage 0 既有测试不回归），且每个 AC 至少有一条断言。证据：pytest 退出码 0 + 用例名映射 AC。

## Task 12: 端到端冒烟（复用运行中服务）
- **Status**: `completed`
- **Completion Evidence**: TR-12.1 通过（真实 HTTP + uvicorn + celery worker `--pool=solo` + mysql 3308 + redis 6379，非 eager）：杀掉旧进程后用更新后的 venv 重启 uvicorn(:8000) 与 worker；冒烟脚本依次验证——POST /api/datasets(preset core_scenario)→202→轮询 SUCCEEDED/INGESTION_COMPLETE，output_refs metrics=300/logs=13/spans=20/events=6/relations=4；GET /metrics?entity_id=payment-db→60；GET /quality→0 issues；POST /{id}/graph→SUCCEEDED/GRAPH_BUILT，GET graph→node 5/edge 4；POST /api/datasets/upload(upload_sample.csv)→202→metrics=6；POST /api/datasets(preset rcaeval，本地真实格式 rcaeval_tiny)→202→SUCCEEDED，熔化 metrics=12(3×4)/logs=3/spans=3/ground_truth=3，checkoutservice cpu=3；GET /api/datasets 列表 total=3；openapi 含 /api/datasets。最佳努力项：未走 hf:// 网络下载（此前环境 SSL/代理报错），改用本地 rcaeval_tiny（从 RCAEval 真实字节抽取的真实格式）经 API 走同一 preset_rcaeval 分支，等价验证熔化与真值写入。问题记录：httpx 默认走环境代理导致 502，设 trust_env=False 直连修复。
- **Priority**: high
- **Depends On**: Task 11
- **Description**:
  - 复用 Stage 0 已运行的 mysql(3308)/redis/uvicorn(8000)/celery worker（`--pool=solo`）/vite(5173)，必要时重启。
  - 生成 Parquet 夹具：`pip install pyarrow` 后在 assets 目录运行 `generate_parquet_sample.py` 生成 `upload_sample.parquet`（仅生成夹具，不改原文件）。
  - 真实 HTTP 冒烟：登记 core_scenario → 触发导入 → 轮询至 SUCCEEDED → 查询 metrics(payment-db) → 触发图构建 → 查询图快照；再上传 `upload_sample.csv` 验证上传链路。
  - 最佳努力（不阻塞）：若网络可用，用 `hf://` 下载一个真实 RCAEval case 到临时目录，通过 API 以 `preset_scenario=rcaeval` 触发导入，验证熔化计数与 `GroundTruthLabel`；网络不可用则跳过（pytest 已用本地 rcaeval_tiny 夹具覆盖 AC-13）。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-8, AC-9, AC-11
- **Test Requirements**:
  - `rule` TR-12.1: 冒烟各步骤 HTTP 200/202，导入后计数正确（metrics 300、图 node 5/edge 4），上传批次入库 6 条。证据：冒烟脚本输出。
