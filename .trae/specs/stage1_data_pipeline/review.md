# Stage 1 数据链路 - Independent Review

实现队列已排空（Task 1–Task 12 全部 completed）。本文件记录独立审查检查点。

## 检查点（Checkpoints）

- [x] CP-R0: 回归与构建：pytest 全绿（含 Stage 0 不回归）；前端 npm run build 通过；无新增未声明依赖
  - **Type**: `rule`
  - **Covers**: TR-1.1, TR-10.1, TR-11.1, TR-12.1
  - **Evidence**: 独立审查在 `backend` 重跑 `.\.venv\Scripts\python.exe -m pytest tests -q` → exit 0，`19 passed`（15 Stage 1 + 4 Stage 0）；在 `frontend` 重跑 `npm.cmd run build` → exit 0，38 modules 转换产出 dist；`requirements.txt` 已声明 `pyarrow>=15.0` 与 `python-multipart>=0.0.9`；业务包 grep `pandas` 无匹配。

- [x] CP-R1: core_scenario 预置导入计数正确（metrics 300 / logs 13 / spans 20 / events 6 / entities 5 / relations 4 / quality 0）
  - **Type**: `rule`
  - **Covers**: AC-1, TR-6.1
  - **Evidence**: [test_data_pipeline.py L69-86](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L69-L86) 断言各模态计数，任务 SUCCEEDED/INGESTION_COMPLETE；端到端冒烟（真实服务）亦验证 metrics=300。

- [x] CP-R2: 四种上传格式（csv/json/jsonl/parquet）各解析入库 6 条
  - **Type**: `rule`
  - **Covers**: AC-2, TR-2.1
  - **Evidence**: [test_data_pipeline.py L91-109](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L91-L109) 参数化四格式，断言 `res["count"]==6` 且首条 metric_value=82.0、metric_name=request_latency_p95_ms。

- [x] CP-R3: 字段别名映射生效（time→event_time、service→entity_id、value→metric_value 等）
  - **Type**: `rule`
  - **Covers**: AC-3, TR-3.2
  - **Evidence**: [test_data_pipeline.py L114-132](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L114-L132) 断言映射；[field_mapping.py FIELD_MAP](file:///D:/code/medium/AIOps/backend/aiops_platform/modules/data_processing/field_mapping.py) 含 time→event_time_raw、service→entity_id、value→metric_value 及 camelCase 别名。

- [x] CP-R4: 缺失必需实体字段 → IMPORT_BLOCKED_OR_NEEDS_MAPPING，0 条入库
  - **Type**: `rule`
  - **Covers**: AC-4, TR-4.1
  - **Evidence**: [test_data_pipeline.py L144-148](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L144-L148)；[quality.py](file:///D:/code/medium/AIOps/backend/aiops_platform/modules/data_processing/quality.py) 无 entity 键时 disposition=BLOCKED。

- [x] CP-R5: 非法时间戳 → INVALID_RECORD_DETECTED（带行号），其余入库（PARTIAL）
  - **Type**: `rule`
  - **Covers**: AC-5, TR-4.1
  - **Evidence**: [test_data_pipeline.py L151-160](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L151-L160) 断言 row_number==2、入库==1。

- [x] CP-R6: 重复记录 → DUPLICATE_RECORD_DETECTED（duplicate_count=1），去重后入库
  - **Type**: `rule`
  - **Covers**: AC-6, TR-4.1
  - **Evidence**: [test_data_pipeline.py L163-172](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L163-L172) 断言 duplicate_count==1、入库==2。

- [x] CP-R7: 实体 ID 为内部 ent_ 前缀并可映射回外部标识；inventory 优先定类型（payment-db=DATABASE）；无 inventory 上传自动建 SERVICE
  - **Type**: `rule`
  - **Covers**: AC-7, TR-5.1, TR-5.2
  - **Evidence**: [test_data_pipeline.py L189-213](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L189-L213)；[entity_resolver.py](file:///D:/code/medium/AIOps/backend/aiops_platform/modules/data_processing/entity_resolver.py)。

- [x] CP-R8: 有拓扑数据集图构建成功（node 5 / edge 4，节点关联 entity_id、边关联 relation_id）；无拓扑数据集返回 GRAPH_NOT_APPLICABLE 且 status=SUCCEEDED（非 FAILED）
  - **Type**: `rule`
  - **Covers**: AC-8, TR-8.1
  - **Evidence**: [test_data_pipeline.py L218-248](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L218-L248)；[graph_builder.py](file:///D:/code/medium/AIOps/backend/aiops_platform/modules/data_processing/graph_builder.py)。

- [x] CP-R9: GET /datasets/{id}/metrics 支持 entity_id / metric_name / start / end 过滤，返回可被 Stage 2 消费的字段
  - **Type**: `rule`
  - **Covers**: AC-9, TR-9.1
  - **Evidence**: [test_data_pipeline.py L253-267](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L253-L267) 断言 payment-db 返回 60 条、每条含 event_time/metric_value、metric_name 过滤生效；[datasets.py L213-239](file:///D:/code/medium/AIOps/backend/aiops_platform/api/routers/datasets.py#L213-L239)。

- [x] CP-R10: 业务代码（modules/、tasks/、api/）无 expected/ 路径字面量；仅 tests/ 引用真值目录
  - **Type**: `rule`
  - **Covers**: AC-10
  - **Evidence**: 独立审查 grep `backend/aiops_platform` 全目录 `expected` → 无匹配；[test_data_pipeline.py L272-285](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L272-L285) 作为测试断言；仅 tests/ 引用。

- [x] CP-R11: 任务生命周期可追溯：TaskEvent ≥4，形成 PENDING→QUEUED→RUNNING→SUCCEEDED 链，output_refs 非空
  - **Type**: `rule`
  - **Covers**: AC-11, TR-7.1, TR-11.1
  - **Evidence**: [test_data_pipeline.py L290-306](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L290-L306)；[tasks.py L48-75](file:///D:/code/medium/AIOps/backend/aiops_platform/api/routers/tasks.py#L48-L75) PENDING→投递前 QUEUED；[base.py](file:///D:/code/medium/AIOps/backend/aiops_platform/tasks/base.py) RUNNING→SUCCEEDED。

- [x] CP-R13: 真实格式数据集（RCAEval）单 case 接入：宽→长熔化计数=时间点×指标列；连字符服务名不误拆；真值表 GroundTruthLabel 含 root_cause_service 且与 MetricRecord 无外键
  - **Type**: `rule`
  - **Covers**: AC-13
  - **Evidence**: [test_data_pipeline.py L341-385](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L341-L385) 断言 metrics==12(3×4)、frontend-external/workload 不误拆、真值含 root_cause_service=checkoutservice；[models_data.py GroundTruthLabel](file:///D:/code/medium/AIOps/backend/aiops_platform/db/models_data.py) 无 ForeignKey，测试断言 get_foreign_keys 无指向 metric_records；[layout.py rpartition](file:///D:/code/medium/AIOps/backend/aiops_platform/modules/data_processing/layout.py)。

- [x] CP-U1: Part-0.3 规范一致性（字段 snake_case、时间统一 UTC、ID 前缀、来源可追溯、原始/标准化分层、真值独立表）
  - **Type**: `rubric`
  - **Covers**: AC-12
  - **Scale**: 1-5
  - **Anchors**: 1 = 多项不符；3 = 主体符合但有明显遗漏；5 = 全部符合且有测试证据
  - **Pass Threshold**: >= 4
  - **Evidence**: 独立评分 **5**。[test_data_pipeline.py L311-336](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L311-L336) 断言 ID 前缀、UTC 值域(10:00–10:14)、source_id 可追溯、source_timestamp_raw 原始分层、列全小写、ground_truth_labels 独立表；models_data 全字段 snake_case、DateTime(timezone=True)。

- [x] CP-U2: 格式鲁棒性（同一标准化层同时容纳合成与真实数据；布局识别/别名表/时间解析在核心层，来源差异收敛于 Adapter）
  - **Type**: `rubric`
  - **Covers**: AC-14
  - **Scale**: 1-5
  - **Anchors**: 1 = 来源格式硬编码到 Adapter，核心层无法复用；3 = 核心层能处理但来源差异未收敛；5 = 核心层统一处理，新增数据集仅需加 Adapter
  - **Pass Threshold**: >= 4
  - **Evidence**: 独立评分 **5**。[test_data_pipeline.py L392-417](file:///D:/code/medium/AIOps/backend/tests/test_data_pipeline.py#L392-L417) 断言同一 standardizer.ingest_metrics 处理长表 300 + 宽表 12，is_wide_metrics/melt_wide_metrics 位于 data_processing 包，Adapter 仅 _find_file 探测后委托。

## Review History

### Review R1
- **Result**: `pass`
- **Reviewer**: 独立子代理（fresh context，只读，未修改任何文件）
- **Commands Re-Run Independently**:
  - `backend`: `.\.venv\Scripts\python.exe -m pytest tests -q` → exit 0, 19 passed
  - `frontend`: `npm.cmd run build` → exit 0, 38 modules, dist 产出
- **Checkpoint Summary**: 全部 14 个检查点（CP-R0..CP-R13、CP-U1、CP-U2）pass；0 fail / 0 blocked。
- **Actionable Findings**: 无。
- **Advisory Findings**（不阻塞通过）:
  1. NFR-4 字面写"仅新增 pyarrow"，实现另追加了已声明的 `python-multipart`（FastAPI File/Form 上传所必需，已写入 requirements.txt）。属合理追加，建议后续在文档约束中补注"上传所需 python-multipart 除外"，不影响验收。
  2. pytest 输出 1 条上游 `StarletteDeprecationWarning`（httpx/starlette.testclient），不影响通过。
- **Completion Criteria Met**: 所有任务 completed；所有检查点 checked；每条 rule 有通过证据；两条 rubric（AC-12=5、AC-14=5）均达阈值；最新 Review = pass；无 actionable finding 残留。Stage 1 验收通过。
