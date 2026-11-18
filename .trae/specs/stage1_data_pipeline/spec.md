# AIOps Stage 1 数据管理与处理链路 - 产品需求文档（PRD）

## Overview

* **Summary**：在 Stage 0 已可运行的工程骨架（FastAPI + SQLAlchemy 2.x + Celery + Vue3 + MySQL/Redis）之上，落地 M1（数据管理与接入）和 M2（数据处理与关系建模），打通“数据导入 → 解析映射 → 标准化 → 实体关联 → 按需图构建 → 供下游检测消费”的完整数据链路。

* **Purpose**：为 Stage 2 异常检测引擎提供一份可直接消费的、可追溯的标准化业务数据产物，并满足 `docs/aiops_test_assets_v1` 对 Stage 1 的验收契约。

* **Target Users**：后端/算法开发者（通过 API 与标准化数据接口消费）、前端用户（通过工作台上传与查看数据）。

## Goals

* 支持预置数据集（`core_scenario`，即 SC-001）接入，完整导入并标准化 metrics/logs/traces/events/topology/service\_inventory。

* 支持用户上传 CSV / JSON / JSONL / Parquet 四种格式，含字段别名映射。

* 实现 Part-0.3 规定的统一 Schema（snake\_case、UTC 时间、稳定内部 ID、来源可追溯、原始/标准化分层）。

* 实现数据质量检查：必需字段缺失、非法时间戳、重复记录，按 `expected/quality_expected.json` 报告对应问题码。

* 建立业务实体 ID 与跨数据源映射（`ent_` 内部 ID + 外部标识映射）。

* **兼容真实数据集格式**：支持 RCAEval 的宽表 metrics（`time` 列 + 大量 `<service>_<metric>` 列）、Unix 时间戳、精简/异构的 logs 与 traces（camelCase 字段），避免管线仅适配合成数据。

* 实现按需图构建：从拓扑派生服务拓扑图快照；无拓扑时返回 `GRAPH_NOT_APPLICABLE` 而非失败。

* 提供标准化数据查询接口，供 Stage 2 检测模块直接调用。

* 导入与图构建作为 Celery 异步任务执行，沿用 Stage 0 任务生命周期（状态机 + 事件）。

## Non-Goals

* 不实现异常检测（M3）、异常关联/根因（M4）、知识库 RAG（M5）、LangGraph 诊断（M6）—— 后续阶段。

* 不做 RCAEval 完整评测套件与全量数据下载（Stage 1 仅实现 RCAEval 单 case 接入以验证真实格式鲁棒性；完整评测留待后续阶段）。SC-001/core\_scenario 仍是确定性验收基线。

* 不引入图数据库；图快照首期存于关系表 + Python 进程内构建（Part-0.3 §13.3 允许）。

* 不做特征提取/窗口聚合（留给 Stage 2 检测器按需处理；本阶段只保证标准化记录可按 `entity_id + 时间窗口` 查询）。

* 不做完整商业级前端数据管理页；仅提供最小可用的数据上传与查看视图。

* 不读取或依赖 `docs/aiops_test_assets_v1/expected/` 下任何文件（仅测试脚本可读取）。

## Background & Context

**数据资产研究结论**（已通读 `docs/aiops_test_assets_v1/`）：

* SC-001 `core_scenario/`：电商微服务，payment-db 连接池耗尽。窗口 2026-01-15 10:00–10:14 UTC。5 实体（api-gateway、order-service、payment-service、inventory-service = SERVICE；payment-db = DATABASE）。

  * `metrics.csv`：300 行，列 `timestamp,entity_id,entity_type,instance_id,metric_name,metric_value,unit,source_id`，1 分钟粒度。

  * `logs.jsonl`：13 条，字段 `timestamp,level,service_id,instance_id,trace_id(可空),message,event_code`。

  * `traces.jsonl`：20 span，4 条 trace，字段含 `parent_span_id(可空)`、`attributes`。

  * `events.csv`：6 行，列 `event_id,timestamp,event_type,entity_id,severity,description,scenario_id`。

  * `topology.json`：`nodes[]`（id/entity\_type/name/instance\_id/host\_id）、`edges[]`（edge\_id/source/target/relation ∈ {CALLS, USES\_DATABASE}）。

  * `service_inventory.json`：`entities[]`（entity\_id/entity\_type/display\_name/instance\_id/host\_id/team）。

* `upload_formats/`：CSV/JSON/JSONL 字段为 `timestamp,service_id,metric_name,metric_value,unit`（注意用 `service_id` 而非 `entity_id`，且无 entity\_type/instance\_id/source\_id）；JSON 包裹为 `{"records":[...]}`；JSONL 每行一条。`upload_alias_fields.csv` 别名：`time→timestamp, service→service_id, metric→metric_name, value→metric_value, unit→unit, host→host`。

* `quality_cases/`：`missing_required_field.csv` 缺 `service_id` 列；`invalid_timestamp.csv` 第 2 行时间戳为 `not-a-timestamp`；`duplicate_records.csv` 前两行完全相同。

* `docs/field_mapping_template.csv`：测试夹具，定义 `service_id→entity_id` 等映射目标；**必须映射到 Part-0.3 规范 Schema，不得静默另造生产 Schema**。

* **CSV BOM**：所有测试资产 CSV 首字节为 U+FEFF，必须用 `encoding="utf-8-sig"` 读取（已记录问题，不重复踩坑）。

* **Parquet 夹具缺失**：`upload_sample.parquet` 不存在，`generate_parquet_sample.py` 依赖 pyarrow。Stage 1 需安装 pyarrow 并生成该夹具后再测。

* `expected/quality_expected.json`（验收契约）：missing→`IMPORT_BLOCKED_OR_NEEDS_MAPPING`；invalid\_timestamp→`INVALID_RECORD_DETECTED`；duplicate→`DUPLICATE_RECORD_DETECTED` 且 `expected_duplicate_count:1`。`policy_note`：只要求**识别并报告**，不强制整批阻断 vs 隔离坏行的具体处置。

* `expected/detection_ground_truth.csv`（Stage 2 用）：每行 `(scenario_id,timestamp,entity_id)`，决定 Stage 1 标准化 metrics 必须能按此粒度查询。

**真实数据集格式核验**（按用户要求，避免管线过拟合合成数据；已实际拉取 RCAEval 真实字节 + 核对 PetShop 文档）：

* **RCAEval（高优先级预置，HF:** **`phamquiluan/RCAEval`）**——以 RE2-OB case `re2ob_checkoutservice_cpu_1` 实测：

  * `cases.parquet`（索引，735 行 × 22 列）：`case, root_cause_service, fault, inject_time(Unix), n_metrics, n_timesteps, time_start, time_end, has_logs, n_logs, has_traces, n_traces, ...` —— 即根因/故障/注入时间的真值来源。

  * `metrics.parquet`：shape (1441, 73) —— **宽表**：1 个 `time` 列（int64，Unix 秒，如 `1705353846`）+ 72 个 `<service>_<metric>` 列（如 `adservice_cpu`、`checkoutservice_mem`、`frontend_latency-90`、`currencyservice_error`、`frontend-external_workload`）。metric 类型编码在列名后缀，服务名是最后一个 `_` 之前的前缀。**无** entity\_id/service\_id/instance\_id/source\_id 列。

  * `logs.parquet`：shape (171322, 3)，列 `timestamp`(Int64 Unix) / `container_name` / `message` —— **无** level/trace\_id/instance\_id。

  * `traces.parquet`：shape (391997, 11)，**camelCase** 列：`time`(字符串 `HH:MM`，仅展示用) / `traceID` / `spanID` / `serviceName` / `methodName` / `operationName` / `parentSpanID` / `startTimeMillis`(epoch ms) / `startTime`(epoch μs) / `duration` / `statusCode`。真实时序取 `startTimeMillis`。

  * 无 per-case topology 文件；拓扑为系统级静态服务图（Online Boutique/Sock Shop/Train Ticket），本阶段不强制提供（→ `GRAPH_NOT_APPLICABLE` 路径必须可用）。

* **PetShop（中优先级，Amazon）**：`metrics.csv` + service\_map 边文件 + 68 个 issue 文件夹（含真值标注）；5 分钟粒度，41 组件，latency/requests/availability 指标；同样是宽表（pyrca 期望 time×metric 矩阵）。

* **与合成 core\_scenario 的关键差异**：合成是长表 + ISO8601 + 显式 entity\_id/topology.json；真实是宽表 + Unix 时间戳 + 精简/异构日志轨迹 + 无独立拓扑文件。因此标准化层必须做「宽→长熔化」「Unix→UTC」「camelCase/异构列归一」，且质量检查不得假设列集合固定。

**现有架构（Stage 0，已冒烟通过）**：

* `backend/aiops_platform/`：`core/`（ids/time/errors/enums）、`db/`（base/session/models 仅 TaskRun/TaskEvent）、`tasks/`（celery\_app/base/sample）、`api/`（schemas/deps/routers/{health,tasks}）、`main.py`、`modules/`（M1–M6 空占位）。

* 任务通过 `api/routers/tasks.py` 的 `TASK_DISPATCH` 字典派发；Celery `--pool=solo` 运行；`conftest.py` 设 sqlite + eager 模式。

* `core/enums.py` 已定义 `TaskType`（含 DATA\_INGESTION / DATA\_PROCESSING / ENTITY\_MAPPING / GRAPH\_BUILD）与 `BusinessResultCode`（含 GRAPH\_NOT\_APPLICABLE、PARTIAL\_DATA\_PROCESSED），可直接复用扩展。

## Functional Requirements

* **FR-1 数据集登记**：可创建/登记数据集版本（`dsv_`），记录来源、版本、内容 hash、创建时间；预置数据集与用户上传数据统一纳入。

* **FR-2 预置数据集接入**：提供 core\_scenario Adapter，按固定文件名读取 `datasets/core_scenario/` 下 6 类文件并触发导入。

* **FR-3 用户文件上传**：`POST` 上传 CSV/JSON/JSONL/Parquet，服务端保存原始文件到可配置 staging 目录，登记数据源元信息，触发异步导入任务。

* **FR-4 多格式解析**：解析 CSV（utf-8-sig）、JSON（`{"records":[...]}`）、JSONL（逐行）、Parquet（pandas+pyarrow），统一输出记录字典列表。

* **FR-5 字段别名映射**：按 `field_mapping_template` + 别名表把外部字段（`service_id/time/metric/value/...`）映射到 Part-0.3 规范字段（`event_time/entity_id/metric_name/metric_value/metric_unit/...`）。

* **FR-6 数据标准化**：把记录转为统一 Metrics / Logs / Traces / Events / Topology 标准结构，时间统一 UTC，保留原始值与来源。

* **FR-7 数据质量检查**：检查必需字段、时间格式、重复记录，生成质量问题清单（含问题码、行号、原因）与质量报告。

* **FR-8 实体关联与映射**：建立内部 `ent_` 实体 ID；外部标识（`service_id`/`entity_id`）按来源作用域映射到内部实体；无 inventory 的上传数据从 `service_id` 自动创建 SERVICE 实体。

* **FR-9 拓扑与图构建**：导入 topology/service\_inventory 生成实体与 `TopologyRelation`；按需触发图构建生成 `GraphSnapshot`/`GraphNode`/`GraphEdge`；无拓扑返回 `GRAPH_NOT_APPLICABLE`。

* **FR-10 标准化数据查询**：提供按 dataset\_version + entity + metric + 时间范围查询标准化 metrics 的接口，供 Stage 2 消费。

* **FR-11 任务化执行**：导入（`DATA_INGESTION`）与图构建（`GRAPH_BUILD`）走 Celery + TaskRun 状态机，状态变化记录为 TaskEvent，结果反映在 `business_result_code` 与 `output_refs`。

* **FR-12 质量与结果查询**：可查询某数据集版本的质量报告、导入批次状态、图快照。

* **FR-13 真实格式归一（宽→长 / Unix / camelCase）**：

  * 时间解析：自动识别 ISO8601 与 Unix epoch（秒/毫秒），统一转 UTC datetime。

  * metrics 布局识别：若表含 `time` 列且其余列形如 `<service>_<metric>`，判定为宽表，熔化为长记录 `(event_time, entity_id=service, metric_name, metric_value)`；否则按长表逐行映射。

  * 异构 logs/traces 归一：容忍可选字段缺失；camelCase 字段（`serviceName/traceID/spanID/parentSpanID/startTimeMillis/duration/statusCode` 等）映射到规范 snake\_case 字段。

* **FR-14 真实数据集（RCAEval）预置接入 + 真值隔离**：提供 RCAEval case Adapter，读取 `metrics/logs/traces`（parquet/csv/json 任一）并可选读取 `cases.parquet` 索引，把根因/故障/注入时间写入独立的真值表（与特征表物理隔离，不参与特征拼接），供后续评测使用。

## Non-Functional Requirements

* **NFR-1 规范一致性**：字段 snake\_case、时间 UTC/RFC3339、ID 前缀符合 Part-0.3 §2；原始与标准化分层；来源可追溯。

* **NFR-2 真值隔离**：业务代码、Agent 工具、模型不得读取 `expected/`；仅测试/离线评价脚本可读取。

* **NFR-3 可测试性**：核心功能可用 pytest（sqlite + eager）覆盖代表性正常与失败场景；不依赖 MySQL 也能跑通。

* **NFR-4 最小依赖新增**：在 Stage 0 基础上仅新增 `pyarrow`（Parquet 解析与夹具生成必需）与 `python-multipart`（FastAPI `Form`/`File` 文件上传的框架硬依赖，`POST /api/datasets/upload` 启用时必须）；不引入 pandas 等重型依赖（Parquet 读写用标准库 + pyarrow 完成，不引入 pandas）。两项均已写入 `backend/requirements.txt`。

* **NFR-5 不破坏 Stage 0**：现有 health/task API 与测试保持通过。

* **NFR-6 测试不依赖外网**：真实格式用本地缓存的小样本夹具（从 RCAEval 真实字节抽取的几行）验证，pytest 无需联网；RCAEval 全量下载仅在冒烟/人工验证时按需进行。

## Constraints

* **Technical**：Python 后端复用 Stage 0 栈；测试默认 sqlite + StaticPool（见 `db/session.py`），生产 MySQL；不引入图数据库。

* **Business**：必须遵循 Part-0.3（数据规范）、Part-0.4（任务生命周期/错误处理）、Part-2.3（M1/M2 职责）、Part-2.5（Stage 1 交付与验收）。

* **Dependencies**：`pyarrow`（Parquet 解析 + 生成夹具）、`python-multipart`（FastAPI 文件上传 `Form`/`File` 必需）；测试资产位于 `docs/aiops_test_assets_v1/`（只读，不修改）。

* **Scope**：`thesis-code/` 只读备份，禁止导入或纳入构建；不修改 `docs/` 设计文档（除非实现与文档冲突且经确认）。

## Assumptions

* 上传文件均为指标类数据（metrics 语义）；logs/traces/events/topology 仅通过预置数据集 Adapter 导入（Stage 1 不提供这几类的用户上传表单）。

* 时间戳可能为 ISO8601（`...Z`）或 Unix epoch（秒/毫秒）；解析器自动识别，均失败才判为非法时间戳。

* metrics 可能是长表（每行 entity\_id+metric\_name+metric\_value，如 core\_scenario/上传）或宽表（一个 time 列 + 多个 `<service>_<metric>` 列，如 RCAEval）；标准化层需自动识别并统一熔为长记录。

* logs/traces 的列集合因来源而异（RCAEval logs 仅 timestamp/container\_name/message；traces 为 camelCase：traceID/spanID/serviceName/startTimeMillis/duration/statusCode）；可选字段缺失时不阻断，留空。

* 同一数据集版本内重复记录按完整内容去重；跨批次不强制去重。

* 前端数据页为最小可用版，不作为完整 M8 交付（M8 完整页在 Stage 5）。

## Acceptance Criteria

### AC-1: 预置数据集完整导入

* **Type**: `rule`

* **Given**: SC-001 `core_scenario` 作为预置数据集登记

* **When**: 触发 `DATA_INGESTION` 任务并完成

* **Then**: 标准化数据入库且行数与源一致：metrics=300、logs=13、spans=20、events=6、entities=5、topology relations=4

* **Pass Condition**: 数据库查询各表计数等于上述值；任务状态 `SUCCEEDED`，`business_result_code=INGESTION_COMPLETE`

* **Evidence**: pytest 断言计数 + 冒烟 API 查询

### AC-2: 四种上传格式可解析

* **Type**: `rule`

* **Given**: `upload_formats/` 下 `upload_sample.csv/json/jsonl/parquet`

* **When**: 分别上传四种格式并完成导入

* **Then**: 每种格式解析出 6 条标准化 metric 记录，字段值正确

* **Pass Condition**: 四批次各入库 6 条，metric\_value/metric\_name 与源一致

* **Evidence**: pytest 参数化四种格式断言记录数与抽样字段

### AC-3: 字段别名映射

* **Type**: `rule`

* **Given**: `upload_alias_fields.csv`（列名 time/service/metric/value/unit/host）

* **When**: 上传并导入

* **Then**: 别名正确映射到规范字段，记录可入库且 metric\_value 与源一致

* **Pass Condition**: 至少 1 条记录的 `entity_id` 来自 `service` 列、`metric_value` 来自 `value` 列、`event_time` 来自 `time` 列

* **Evidence**: pytest 断言映射后字段值

### AC-4: 质量-缺失必需字段

* **Type**: `rule`

* **Given**: `missing_required_field.csv`（无 service\_id/entity\_id 列）

* **When**: 导入

* **Then**: 报告 `IMPORT_BLOCKED_OR_NEEDS_MAPPING`，不产生标准化记录

* **Pass Condition**: 质量报告含该问题码；该批次 metric 记录数=0

* **Evidence**: pytest 断言问题码与记录数

### AC-5: 质量-非法时间戳

* **Type**: `rule`

* **Given**: `invalid_timestamp.csv`（第 2 行 `not-a-timestamp`）

* **When**: 导入

* **Then**: 报告 `INVALID_RECORD_DETECTED`，第 2 行被隔离，其余行入库

* **Pass Condition**: 质量报告含该问题码并指向第 2 行；该批次入库记录数 = 总行数 − 1

* **Evidence**: pytest 断言问题码、行号与入库计数

### AC-6: 质量-重复记录

* **Type**: `rule`

* **Given**: `duplicate_records.csv`（前两行相同）

* **When**: 导入

* **Then**: 报告 `DUPLICATE_RECORD_DETECTED` 且 `duplicate_count=1`，去重后唯一记录入库

* **Pass Condition**: 质量报告含该问题码与 duplicate\_count=1；入库记录为去重后的唯一行

* **Evidence**: pytest 断言问题码、计数与入库结果

### AC-7: 实体关联与跨源映射

* **Type**: `rule`

* **Given**: core\_scenario 导入完成（含 service\_inventory）

* **When**: 查询任意标准化 metric/log/span/event

* **Then**: 其 `entity_id` 为内部 `ent_` ID，并可通过映射追溯到外部标识（如 `payment-db`）；无 inventory 的上传数据从 `service_id` 自动生成 SERVICE 实体

* **Pass Condition**: 标准化记录的 entity\_id 匹配 `ent_` 前缀；存在 EntityMapping 把外部 id 映到内部；上传批次有自动创建的实体

* **Evidence**: pytest 断言前缀、映射存在性、自动建实体

### AC-8: 按需图构建

* **Type**: `rule`

* **Given**: core\_scenario 已导入（含拓扑）；另存在一个无拓扑的上传数据集

* **When**: 分别触发 `GRAPH_BUILD`

* **Then**: core\_scenario 生成 GraphSnapshot（node\_count=5、edge\_count=4），节点关联 entity\_id、边关联 relation；无拓扑数据集返回 `GRAPH_NOT_APPLICABLE` 且任务 `SUCCEEDED`（非 FAILED）

* **Pass Condition**: 图快照计数正确；无拓扑任务 business\_result\_code=GRAPH\_NOT\_APPLICABLE，status=SUCCEEDED

* **Evidence**: pytest 断言两类结果

### AC-9: 标准化数据查询接口

* **Type**: `rule`

* **Given**: core\_scenario 已导入

* **When**: 调用查询接口，指定 dataset\_version + entity\_id=payment-db + 时间范围

* **Then**: 返回该实体在范围内的标准化 metric 记录，可按 metric\_name 过滤

* **Pass Condition**: 返回记录数与库内一致（payment-db 4 metric × 覆盖时间点）；可被 Stage 2 直接消费

* **Evidence**: pytest + 冒烟 HTTP 调用

### AC-10: 真值目录隔离

* **Type**: `rule`

* **Given**: 业务代码与 Agent 工具目录

* **When**: 全仓搜索 `expected` 路径引用

* **Then**: 仅 `backend/tests/` 下测试脚本引用 `docs/aiops_test_assets_v1/expected/`；业务模块、tasks、api 不引用

* **Pass Condition**: Grep 确认业务代码无 `expected` 路径字面量

* **Evidence**: Grep 结果

### AC-11: 任务生命周期可追溯

* **Type**: `rule`

* **Given**: 触发一次 DATA\_INGESTION 与一次 GRAPH\_BUILD

* **When**: 查询任务详情

* **Then**: 任务经历 PENDING→QUEUED→RUNNING→SUCCEEDED（或 PARTIAL\_SUCCEEDED），状态事件可查，`output_refs` 含 dataset\_version\_id / batch\_id / graph\_snapshot\_id 等引用

* **Pass Condition**: TaskEvent 至少 4 条且终态正确；output\_refs 非空

* **Evidence**: pytest 断言事件序列与终态

### AC-12: 与 Part-0.3 规范一致性

* **Type**: `rubric`

* **Dimension**: 数据模型与实现对 Part-0.3 全局数据规范的遵循度

* **Scale**: 1-5

* **Anchors**: 1 = 字段命名/时间/ID 多处违反规范；3 = 核心 Schema 对齐但来源追溯或分层缺失；5 = 字段 snake\_case、UTC 时间、ID 前缀、来源可追溯、原始/标准化分层均满足

* **Pass Threshold**: >= 4

* **Evidence**: 审查 `models_data.py` 与标准化代码

### AC-13: 真实数据集（RCAEval）单 case 接入

* **Type**: `rule`

* **Given**: 本地缓存的 RCAEval RE2-OB 小样本（从真实字节抽取：宽表 metrics、3 列 logs、camelCase traces），以及 `cases` 索引中的 `root_cause_service=checkoutservice` / `fault=cpu` / `inject_time`

* **When**: 触发 RCAEval case 导入

* **Then**: metrics 被宽→长熔化（每个 `<service>_<metric>` 单元格生成一条长记录，Unix `time` 转 UTC），logs/traces 异构列归一入库，根因/故障/注入时间写入独立真值表

* **Pass Condition**: 熔化后记录数 = 时间点数 × 指标列数；至少 1 条 metric 的 `entity_id` 来自列名前缀（如 `checkoutservice`）、`metric_name` 来自后缀（如 `cpu`）；真值表存在 `root_cause_service=checkoutservice` 记录且与 MetricRecord 无外键耦合

* **Evidence**: pytest（用本地小样本夹具，不联网）断言

### AC-14: 格式鲁棒性（同一标准化层容纳真实与合成）

* **Type**: `rubric`

* **Dimension**: 标准化/解析层对真实数据格式差异的适应能力，不写死单一来源

* **Scale**: 1-5

* **Anchors**: 1 = 仅适配合成长表/ISO，真实宽表/Unix/camelCase 无法导入；3 = 能导入真实数据但靠大量来源特判硬编码；5 = 通过布局识别 + 别名表 + 统一时间解析优雅适配，新增数据集只需加 Adapter 不改核心

* **Pass Threshold**: >= 4

* **Evidence**: 审查 `parsers.py` / `field_mapping.py` / `standardizer.py`，确认宽长表识别与时间解析在核心层、来源差异收敛于 Adapter 层

## Open Questions

* 无阻塞性问题。Parquet 夹具需在实现阶段生成（已在假设与约束中说明）。

