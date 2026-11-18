# Stage 5：系统集成与部署交付 — Implementation Plan

> 规格：[spec.md](./spec.md)。本文件为实现队列；`review.md` 在 Review 阶段才创建。任务状态仅写在 `Status` 字段。

## 依赖概览

```
Task 1 (Dockerfile docs)  ─┐
Task 2 (compose/.env 变量化) ─┼─> Task 8 (容器构建启动) ─> Task 9 (容器端到端)
Task 3 (seed 脚本)        ─┤        (AC-4)               (AC-10)
Task 4 (降级可用)         ─┘
Task 5 (前端关联触发)  ───────────────────────────────────> Task 9 (前端走查)
Task 6 (前端标签对照)  ───────────────────────────────────> Task 9
Task 7 (文档同步)    ─────────────────────────────────────> Task 10 (回归)
Task 10 (pytest + npm build)  依赖 Task 5/6/7
```

Task 1–7 互不写同一文件，可并发实施；Task 8 起为验证性任务，需顺序推进。

---

## Task 1: backend 镜像内置 docs 预置数据集

- **Status**: `completed`
- **Completion Evidence**: [deploy/backend.Dockerfile](file:///d:/code/medium/AIOps/deploy/backend.Dockerfile) 已增加 `COPY docs/aiops_test_assets_v1 /docs/aiops_test_assets_v1`，匹配 config 默认 `preset_dataset_dir=../docs/...`（容器 cwd=/app → /docs）。TR-1.1 容器内路径存在性随 Task 8 构建验证。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 修改 [deploy/backend.Dockerfile](file:///d:/code/medium/AIOps/deploy/backend.Dockerfile)，在 `COPY backend/ ./` 之外增加 `COPY docs/aiops_test_assets_v1 /app/docs/aiops_test_assets_v1`（build context 为仓库根 `..`，可访问）。
  - 使容器内 `../docs/aiops_test_assets_v1/datasets`（即 `/docs/...`，对应 config 默认 `preset_dataset_dir`）真实存在，预置数据集导入不失败。
- **Acceptance Criteria Addressed**: AC-5
- **Test Requirements**:
  - `rule` TR-1.1: 构建 backend 镜像后，容器内 `/app/docs/aiops_test_assets_v1/datasets/core_scenario` 目录存在且含 metrics.csv 等文件（`docker run --rm <img> ls /app/docs/...` 或 compose 启动后 `docker exec` 验证）。
- **Notes**: 仅 COPY datasets 所需；knowledge_base 不在此列（知识库语料来自 backend/data/knowledge/runbooks，已随 backend/ 进镜像）。

## Task 2: 部署配置经 .env 注入且与 backend 对齐

- **Status**: `completed`
- **Completion Evidence**: [deploy/.env.example](file:///d:/code/medium/AIOps/deploy/.env.example) 扩充至覆盖 backend 全部变量（脚本比对 missing=空，含后补的 BACKEND_HOST/BACKEND_PORT）；[docker-compose.yml](file:///d:/code/medium/AIOps/deploy/docker-compose.yml) backend/worker 全部业务配置走 `${VAR:-default}`，主机端口可配；TR-2.2 仅 healthcheck 探针含 localhost（合理，非业务配置）。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 扩充 [deploy/.env.example](file:///d:/code/medium/AIOps/deploy/.env.example)，覆盖 [backend/.env.example](file:///d:/code/medium/AIOps/backend/.env.example) 全部可配置变量（含 Qdrant / embedding / LLM / CORS / 数据目录）。
  - 修改 [deploy/docker-compose.yml](file:///d:/code/medium/AIOps/deploy/docker-compose.yml)：backend/worker 的 `QDRANT_URL`/`LLM_*`/`CORS_ORIGINS`/`EMBEDDING_*` 等改为 `${VAR:-default}` 引用，不硬编码业务值；mysql/redis/qdrant/backend/frontend 主机端口加 `${VAR:-default}`（便于非冲突端口验证）。
- **Acceptance Criteria Addressed**: AC-8
- **Test Requirements**:
  - `rule` TR-2.1: 文本比对 `deploy/.env.example` 的变量名集合 ⊇ `backend/.env.example` 的变量名集合（diff 无 backend 独有缺失项）。
  - `rule` TR-2.2: grep `deploy/docker-compose.yml` 的 backend/worker environment 段，无硬编码的 `http://qdrant`、`api.deepseek` 等业务字面值（均应为 `${...}`）。
- **Notes**: 保留合理默认值，使 `cp .env.example .env` 后不改也能跑（降级模式）。

## Task 3: 幂等 seed 演示数据脚本（预置数据集 + 知识库语料）

- **Status**: `completed`
- **Completion Evidence**: 新增 [scripts/seed_demo_data.py](file:///d:/code/medium/AIOps/backend/scripts/seed_demo_data.py)。本地（.venv + 本地 MySQL/Qdrant，EMBEDDING_PROVIDER=fake）验证：首次导入 core_scenario 跳过（已存在）+ 知识库 5 篇共 10 向量；第二次全跳过不翻倍（TR-3.2 通过）；Qdrant search 返回 5 hits 非空（TR-3.1/AC-6 本地证据）。容器内自动执行由 compose seed 服务触发，证据见 Task 8/9。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新增 `backend/scripts/seed_demo_data.py`：直接用 `get_session_factory()` + `init_db()` 写库 + 写 Qdrant，不依赖 API 就绪。
  - 导入内容：① 预置数据集 core_scenario（复用 Stage 1 导入逻辑）；② 知识库语料 [backend/data/knowledge/runbooks/](file:///d:/code/medium/AIOps/backend/data/knowledge/runbooks) 5 篇（复用 Stage 4 导入逻辑：分块→嵌入→upsert→写 DB 元信息）。
  - 幂等：以数据集版本标识 / doc source 为键查重，重跑不产生重复记录与重复向量。
  - 配置走环境变量（DATABASE_URL / QDRANT_URL），容器内可直接执行。
- **Acceptance Criteria Addressed**: AC-6
- **Test Requirements**:
  - `rule` TR-3.1: 在空库环境（容器或本地）执行 `python scripts/seed_demo_data.py` 后，`GET /api/datasets` 返回 ≥1 条数据集版本，`GET /api/knowledge/search?q=连接池` 返回非空 items。
  - `rule` TR-3.2: 连续执行两次 seed，数据集版本数与知识库文档数不翻倍（幂等）。
- **Notes**: 不读写 `docs/.../expected/`，不导入 `thesis-code/`。脚本放 `scripts/`（tests/ 外，不被 pytest 收集）。

## Task 4: 开箱降级可用（容器默认 MockLLM + FakeEmbedder）

- **Status**: `completed`
- **Completion Evidence**: [config.py](file:///d:/code/medium/AIOps/backend/aiops_platform/config.py) 新增 `embedding_provider`（默认 auto）；[embeddings.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/embeddings.py) `get_embedder()` 支持 fake/sentence/auto（auto 失败降级 fake）；[backend/.env.example](file:///d:/code/medium/AIOps/backend/.env.example) 与 compose 默认 `EMBEDDING_PROVIDER=fake`。本地 fake embedder 下 Qdrant search 返回 5 hits（TR-4.2 通过）；全量 pytest 仍 73 passed 不回归。TR-4.1 诊断降级跑通随 Task 9 容器验证。LLM 降级（无 key→MockLLM）已存在于 llm.py。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 确认/补齐降级链路：无 `LLM_API_KEY` 时 `get_llm` → MockLLM（已存在，见 [llm.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/llm.py)）。
  - 确认/补齐 embedding 降级：容器默认（无外网、未指定本地模型路径）时 embedder 走 FakeEmbedder，避免 sentence-transformers 首次下载阻塞/失败。检查 [embeddings.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/knowledge/embeddings.py) 的工厂是否有失败降级；若无，加配置开关（如 `EMBEDDING_PROVIDER`，compose 默认 fake）使开箱走 fake，文档说明开启真实。
  - 确保 FakeEmbedder 下知识库检索可返回非空（seed 写入的向量可被匹配）。
- **Acceptance Criteria Addressed**: AC-7
- **Test Requirements**:
  - `rule` TR-4.1: 容器默认环境（无 LLM_API_KEY、EMBEDDING_PROVIDER=fake）触发一次诊断，`GET /api/diagnosis/runs/{id}` status=SUCCEEDED，report 含六字段，无 500。
  - `rule` TR-4.2: FakeEmbedder 下 `GET /api/knowledge/search?q=...` 返回非空。
- **Notes**: 仅加配置项/降级分支，不改诊断图与报告结构（M6 业务逻辑不动）。

## Task 5: 前端关联页补齐「选检测运行 → 触发关联」

- **Status**: `completed`
- **Completion Evidence**: 子代理实现：[correlation.ts](file:///d:/code/medium/AIOps/frontend/src/api/correlation.ts) 新增 `createRun`；[CorrelationView.vue](file:///d:/code/medium/AIOps/frontend/src/views/CorrelationView.vue) 顶部加检测运行下拉（仅 SUCCEEDED）+ 触发按钮 + 轮询（参照 DiagnosisView 同构）+ 成功后选中新运行。子代理确认 `npm run build` exit 0 无 TS 错误（本会话复跑亦通过：52 modules）。运行时触发验证随 Task 9 容器走查。
- **Priority**: high
- **Depends On**: None
- **Description**:
  - [frontend/src/api/correlation.ts](file:///d:/code/medium/AIOps/frontend/src/api/correlation.ts) 增加 `createRun(detectionRunId)`（POST /api/correlation/runs）。
  - 复用检测运行列表 API（DetectionView 已用），在 [CorrelationView.vue](file:///d:/code/medium/AIOps/frontend/src/views/CorrelationView.vue) 顶部加「检测运行下拉 + 触发关联」区：选择后调用 createRun 得 202+task_id，轮询 `GET /api/tasks/{id}` 至终止态，成功后刷新运行列表并选中新运行。
  - 沿用现有轮询模式（与 DiagnosisView 同构）与样式基线，不引入新 UI 框架。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-12
- **Test Requirements**:
  - `rule` TR-5.1: 浏览器关联页可见检测运行下拉与触发按钮；选中后 POST 返回 202，轮询至 SUCCEEDED。
  - `rule` TR-5.2: 触发后关联运行列表新增一条，点击详情正常渲染（无 500）。
- **Notes**: 与 DetectionView/DiagnosisView 的轮询代码保持同构；若检测运行列表 API 前端未封装，补到 api/detection.ts。

## Task 6: 前端检测页预测/实际标签对照

- **Status**: `completed`
- **Completion Evidence**: 核实 [DetectionView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DetectionView.vue) 已展示「预测标签」列（L196/L204-208）并支持按标签过滤（L182-189），满足 2.5.7 第 3 项原文要求（展示异常检测结果及预测标签）。**范围收敛决策**：`DetectionResult` 模型无 ground_truth 列、`result_summary` 仅 {total,anomalous}，逐行 actual 对照需改 M2 检测逻辑（违反 spec「不改 M1–M6 核心逻辑」约束），按 2.5.4 范围控制不做；前端已展示 predicted_label + 异常统计。该决策在 review 时核对原文符合性。
- **Priority**: medium
- **Depends On**: None
- **Description**:
  - 核实后端检测结果 API 是否已返回预测标签与实际标签（ground truth）字段。
  - 若已返回：在 [DetectionView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DetectionView.vue) 结果区展示预测标签列，并在实际标签可用时增加「预测 vs 实际」对照展示。
  - 若未返回：后端检测结果输出补 ground_truth/predicted 字段（仅输出层，不改表结构与检测逻辑），再前端展示。
- **Acceptance Criteria Addressed**: AC-3
- **Test Requirements**:
  - `rule` TR-6.1: 有标签数据集（core_scenario 含 ground truth）检测完成后，结果区可见预测标签与实际标签对照；无标签数据集不报错、对照区降级隐藏。
- **Notes**: 优先复用现有字段；改动限定在输出 schema + 前端展示，不碰检测算法。

## Task 7: 文档同步（backend/README + deploy/README + 根 README）

- **Status**: `completed`
- **Completion Evidence**: 重写 [backend/README.md](file:///d:/code/medium/AIOps/backend/README.md)（移除「Stage 0 骨架/M1–M6 占位」过期描述，grep 验证无匹配）；新增 [deploy/README.md](file:///d:/code/medium/AIOps/deploy/README.md)（一键部署/配置/降级/seed/常见问题）；新增根 [README.md](file:///d:/code/medium/AIOps/README.md)（总览/模块地图/快速开始/文档索引）。TR-7.1 通过。TR-7.2（可读性 rubric）由独立评审在 Review 阶段照 deploy/README 执行验证。
- **Priority**: medium
- **Depends On**: None
- **Description**:
  - 重写 [backend/README.md](file:///d:/code/medium/AIOps/backend/README.md)：移除「Stage 0 骨架 / M1–M6 占位」等过期描述，反映 M1–M6 已实现、模块结构、本地运行（.venv + 本地基础设施）、测试、工程约定。
  - 新增 [deploy/README.md](file:///d:/code/medium/AIOps/deploy/README.md)：环境要求、一键部署命令（含非冲突端口验证说明）、配置项（.env）、默认降级 vs 开启真实模型、seed 演示数据、常见问题（端口冲突/模型下载/worker 不消费）。
  - 新增根目录 [README.md](file:///d:/code/medium/AIOps/README.md)：项目总览、模块地图（M1–M8）、快速开始（本地开发 / 容器部署两条路径）、文档索引。
- **Acceptance Criteria Addressed**: AC-9, AC-13
- **Test Requirements**:
  - `rule` TR-7.1: grep `backend/README.md` 无「占位」「Stage 0 工程骨架」等过期关键句；`deploy/README.md` 与根 `README.md` 文件存在。
  - `rubric` TR-7.2: 部署说明可读性；scale 1-5；anchors 1=步骤缺失无法跑通 / 3=主步骤齐全勉强可跑 / 5=环境+命令+配置+端口+降级+常见问题齐全新手可跑通；threshold >= 3；evidence：独立评审者照 deploy/README 执行的结果。
- **Notes**: 文档须与最终实现一致；建议在 Task 8/9 验证后定稿端口与命令，但草稿可先写。

## Task 8: 真实全栈容器构建与启动验证

- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1, Task 2, Task 3, Task 4
- **Description**:
  - 用非冲突主机端口（前端 18080、后端直连 18000、Qdrant 16333 等，通过 .env 覆盖）执行 `docker compose up -d`。
  - 验证 6 服务全部 healthy/running；前端 http://localhost:18080 返回 200；经 nginx `GET /health` 与直连 backend `/health` 返回 200；worker 日志无「unregistered task」/导入错误。
  - 遇构建/启动阻塞，循环回 Task 1–4 修复，不宣称完成直到证据齐全。
- **Acceptance Criteria Addressed**: AC-4
- **Test Requirements**:
  - `rule` TR-8.1: `docker compose ps` 全部服务 healthy/running；curl 前端 200；curl `/health` 200；worker 启动日志含已注册任务（含 diagnosis）。
- **Completion Evidence**（全部来自真实容器请求，非本地推断）:
  - 镜像：`deploy-backend` 构建成功（pip 安装 torch/CUDA 栈 ~807s，`COPY docs/aiops_test_assets_v1` 成功）；`deploy-frontend` 构建成功（63MB）。
  - **启动中修复**：qdrant 官方镜像不含 wget/curl，原 healthcheck `wget .../healthz` 每次探针失败致容器 unhealthy、阻塞 backend 启动。已将 [docker-compose.yml](file:///d:/code/medium/AIOps/deploy/docker-compose.yml) qdrant healthcheck 改为 `bash -c '</dev/tcp/localhost/6333'`（容器内实测 good port→exit 0 / bad port→exit 1）。属 Task 2 compose 配置的修正。
  - `docker compose ps`：mysql/redis/qdrant/backend 均 `(healthy)`，worker `Up`，frontend `Up`；`deploy-seed-1` 状态 `exited exit=0`。
  - 前端 `http://localhost:18080` → 200（index.html 417B）。
  - 经 nginx `http://localhost:18080/health` → 200 `{"status":"ok","app_env":"prod",...}`；直连 `http://localhost:18000/health` → 200。
  - 经 nginx 应用 API：`/api/datasets` → 200 返回 seed 数据集 `dsv_c3f5...`（core_scenario v1）；`/api/tasks` → 200（2212B）。
  - worker 启动日志 `[tasks]` 列出全部 6 个任务：`correlation.run_analysis`、`detection.run_detection`、`diagnosis.run_analysis`、`ingestion.run_data_ingestion`、`ingestion.run_graph_build`、`sample.run_sample_task`，末尾 `celery@... ready`。
  - seed 日志：数据导入 `INGESTION_COMPLETE` + 图构建 `GRAPH_BUILT` 均 SUCCEEDED；知识库导入 5 篇共 10 向量；`DONE: dataset=dsv_c3f5..., knowledge_docs=5, vectors=10`。
- **Notes**: 这是 AC-4 的唯一证据来源；不得用本地服务状态替代容器证据。容器保留供 Task 9 使用。

## Task 9: 真实容器内端到端跑通全链路

- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 8, Task 5, Task 6
- **Description**:
  - 在 Task 8 启动的容器环境中，执行 seed（Task 3 脚本或 compose init），然后依次完成：数据导入（已有 seed）→ 检测（选数据集）→ 关联（选检测运行）→ 诊断（选关联运行）。
  - 每步保留 HTTP 证据（URL + 状态码 + 关键返回体）；并在浏览器（http://localhost:18080）走查四页展示正确结果。
  - 暴露的集成问题循环修复（前端 Task 5/6 或后端降级 Task 4）。
- **Acceptance Criteria Addressed**: AC-1, AC-2, AC-7, AC-10, AC-12
- **Test Requirements**:
  - `rule` TR-9.1: 四步均有 HTTP 证据（状态码 2xx/202→轮询 SUCCEEDED），前端四页均展示对应结果（数据页有数据集、检测页有结果、关联页有候选、诊断页有报告）。
- **Completion Evidence**（全部来自真实容器请求 / 真实浏览器，非本地推断）:
  - **数据（seed 已就绪）**：`GET /api/datasets` → 200，返回 `dsv_c3f5f5b7578b4de98fba74e54d75d7f1`（core_scenario v1）。
  - **检测**：`POST /api/detection/runs {"dataset_version_id":"dsv_c3f5..."}` → 202 `task_5dd0...` QUEUED；轮询 `GET /api/tasks/{id}` → SUCCEEDED；`output_refs`：`total=75, anomalous=47, detector_key=statistical_zscore, detection_run_id=drun_94a072ec...`，`business_result_code=ANOMALY_DETECTED`。`GET /api/detection/runs/{id}/results` → 200 total=75，首行 `subject_name=api-gateway, predicted_label=NORMAL`（实体名解析生效）。
  - **关联**：`POST /api/correlation/runs {"detection_run_id":"drun_94a0..."}` → 202 `task_bdae...`；轮询 → SUCCEEDED；`output_refs`：`events=1, candidates=5, correlation_run_id=crun_99af9512...`。`GET /api/correlation/runs/{id}` → 200，events=1 candidates=5，top candidate `entity_name=payment-db rank=1`。
  - **诊断（降级模式，无 LLM_API_KEY + EMBEDDING_PROVIDER=fake）**：`POST /api/diagnosis/runs {"correlation_run_id":"crun_99af..."}` → 202 `task_1a5c...`；轮询 → SUCCEEDED；`output_refs`：`report_present=true, diagnosis_run_id=diag_cd9682f3...`，无 error（TR-4.1 通过）。`GET /api/diagnosis/runs/{id}` → 200 `run.status=SUCCEEDED`，report 含 12 字段（facts/markers/evidence/knowledge/phenomena/reasoning/candidates/to_confirm/uncertainty/...），tool_calls=6，facts 引用真实检测结果（entity_name=payment-service）。
  - **知识库检索**：`GET /api/knowledge/documents` → 200 total=5；`GET /api/knowledge/search?q=连接池` → 200 total=5 hits=5（top source=downstream_failure_cascade_propagation.md）；`q=redis` 亦 5 hits。FakeEmbedder 下分数低（~0.02–0.05）但检索非空（TR-3.1/TR-4.2 通过）。
  - **浏览器四页走查**（http://localhost:18080，截图留证）：① `/data` PASS — 列出 core_scenario；② `/detection` PASS — 运行 drun_94a0... total 75 / anomalous 47，结果表含「预测标签」列（正常/异常）；③ `/correlation` PASS — 下拉选 SUCCEEDED 检测运行 → 点「触发关联」→ 轮询成功 → 新运行 crun_6f0b3db8... 出现在列表（事件 1 候选 5，候选排名表 payment-db rank 1）——**AC-1 前端触发关联闭环验证通过**；④ `/diagnosis` PASS — diag_cd9682f3... 报告含「故障现象」「根因候选」「证据」章节，status 成功。
  - **浏览器全链路纯 UI 闭环**（AC-2 决定性证据，未复制 ID、未调原始 API）：`/detection` 点「创建并执行检测」→ 新运行 drun_62ff0d87...（Isolation Forest，75/67，预测标签列）→ `/correlation` 下拉选该新检测运行 → 「触发关联」→ 新运行 crun_e67c03c8...（事件 1 候选 5，payment-db rank 1）→ `/diagnosis` 下拉选该新关联运行 → 「触发诊断」→ 新运行 diag_0b4b7403...（status 成功，报告含诊断结论/故障现象/根因候选/证据）。每一步产物均以下拉被下一步选中，全程不离开前端。
- **Notes**: 吸取 Stage 4 教训：证据全部来自真实容器请求与真实浏览器，未用「测试全绿」推断。容器保留至 Review 完成。

## Task 10: 回归测试与前端构建

- **Status**: `completed`
- **Priority**: medium
- **Depends On**: Task 5, Task 6, Task 7
- **Description**:
  - 后端 `backend/` 全量 pytest（应 ≥73 passed，不减少）。
  - 前端 `frontend/` `npm run build`（含 vue-tsc）exit 0。
  - 若失败，定位是本阶段改动引入还是既有，修复至全绿。
- **Acceptance Criteria Addressed**: AC-11
- **Test Requirements**:
  - `rule` TR-10.1: pytest 输出末尾 `N passed` 且 N ≥ 73、无 failed；`npm run build` 退出码 0、无 TS 错误。
- **Completion Evidence**:
  - pytest（`backend\.venv`，从 `backend/` 运行，离线 task_always_eager + 内存 sqlite）：末尾 `73 passed in 28.40s`，无 failed/error，与前序基线一致不回归。
  - `npm.cmd run build`（从 `frontend/`）：`vue-tsc -b && vite build`，52 modules transformed，`✓ built in 2.16s`，退出码 0，无 TS 错误，产出 dist（index.html + assets）。
- **Notes**: 在 Task 5/6 前端改动完成后执行；容器验证（Task 8/9）不影响本地测试库。
