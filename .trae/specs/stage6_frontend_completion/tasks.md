# Stage 6（首期）：前端页面补全与诊断报告导出 — Implementation Plan

> 派生自 [spec.md](file:///d:/code/medium/AIOps/.trae/specs/stage6_frontend_completion/spec.md)。先做后端只读端点（不阻塞前端），前端 4 个页面组件并行，最后路由导航集成 + 验证。

## Task 1：后端新增 `/api/datasets/{id}/entities` 只读端点
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 在 [schemas.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py) 新增 `EntityMappingOut`（entity_id / external_entity_id / entity_type / source_id）。
  - 在 [datasets.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/datasets.py) 新增 `GET /api/datasets/{dsv_id}/entities`，返回该数据集的 `EntityMapping` 列表；数据集不存在走现有 `_get_dsv_or_404`（404）。
  - 不改表、不改核心业务逻辑，纯只读。
  - 新增 pytest 用例（离线，内存 sqlite）：构造数据集 + EntityMapping → 断言 200 与字段；不存在的 dsv → 404。
- **Acceptance Criteria Addressed**: AC-2
- **Test Requirements**:
  - `rule` TR-1.1：`GET /api/datasets/{存在的dsv}/entities` 返回 200 且 items 含 external_entity_id/entity_id/entity_type；不存在 dsv 返回 404。证据：`python -m pytest tests/ -k entities` 输出。
- **Completion Evidence**:
  - 新增 `EntityMappingOut`/`EntityMappingListOut`（[schemas.py L129-139](file:///d:/code/medium/AIOps/backend/aiops_platform/api/schemas.py#L129-L139)）与端点 [datasets.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/datasets.py)，响应 `{total, items}`；`entity_type` 由模型 `external_entity_type` 经 validation_alias 映射，未改表。
  - `tests/test_datasets_entities.py` 3 passed；后端全量回归 76 passed，无回归；未触碰核心业务逻辑。

## Task 2：后端新增 `/api/diagnosis/runs/{id}/export` 导出端点 + Markdown 渲染
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 在 [modules/diagnosis/](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis) 新增纯函数 `render_report_markdown(report: dict) -> str`，把已存储的 report（phenomena/candidates/evidence/reasoning/uncertainty/to_confirm 等）渲染为结构化 Markdown；不调用 LLM、不重算、不新增字段。
  - 在 [diagnosis.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py) 新增 `GET /api/diagnosis/runs/{diagnosis_run_id}/export?format=md|json`：
    - run 不存在 → 现有 `_run_or_404`（404）。
    - `report` 为空 → 返回 409 + 明确错误码 `DIAGNOSIS_REPORT_NOT_READY`。
    - `format=json`（默认 md）→ 返回 `Response`，`media_type=application/json`，`Content-Disposition: attachment; filename="diag_<short>.json"`，body 为原 report JSON。
    - `format=md` → `media_type=text/markdown`，附件头，body 为 `render_report_markdown(report)`。
  - 新增 pytest 用例（离线）：构造有 report 的 DiagnosisRun → 断言 md/json 两种格式状态码、Content-Type、Content-Disposition、内容与 `GET /runs/{id}` 的 report 一致；空 report → 409；不存在 → 404。
- **Acceptance Criteria Addressed**: AC-6
- **Test Requirements**:
  - `rule` TR-2.1：md 与 json 导出均返回 200、正确 Content-Type 与 Content-Disposition 附件头，且内容与详情 report 逐字段一致。证据：pytest 输出。
  - `rule` TR-2.2：report 为空 → 409 + DIAGNOSIS_REPORT_NOT_READY；run 不存在 → 404。证据：pytest 输出。
- **Completion Evidence**:
  - 新增纯函数 `render_report_markdown`（[report.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/diagnosis/report.py)，不调 LLM/不重算，末尾附原始 JSON 保证逐字段一致）与端点 [diagnosis.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py) `GET /runs/{id}/export?format=md|json`（默认 md；404 不存在 / 409 空 report / 400 非法格式；带 Content-Disposition 附件头，短码取 id 末 8 位）。
  - `tests/test_stage6_export.py` 6 passed；后端全量回归 82 passed，无回归；内容一致性由测试断言（md 末尾 JSON 解析 == 详情 report）。

## Task 3：前端 API 层补全（knowledge 模块 + 下载辅助）
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新增 [frontend/src/api/knowledge.ts](file:///d:/code/medium/AIOps/frontend/src/api/knowledge.ts)：类型 `KnowledgeDocument` / `KnowledgeDocumentList` / `KnowledgeSearchHit` / `KnowledgeSearchOut`；函数 `createDocument` / `listDocuments` / `searchKnowledge` / `deleteDocument`，复用 `client.ts` 的 `http`。
  - 新增报告导出调用：在 `api/diagnosis.ts` 增加 `exportRun(id, format)` 函数，用 `fetch` + `response.blob()` 触发浏览器下载（不经过 `http`，因 `http` 固定解析 json）；文件名含 run 短码。
- **Acceptance Criteria Addressed**: AC-5, AC-7（前置）
- **Test Requirements**:
  - `rule` TR-3.1：`api/knowledge.ts` 四个函数的请求路径/方法与后端 `/api/knowledge/*` 一致；`exportRun` 生成正确下载 URL。证据：`npm.cmd run build` 类型检查通过 + 代码走查。
- **Completion Evidence**:
  - 新增 [frontend/src/api/knowledge.ts](file:///d:/code/medium/AIOps/frontend/src/api/knowledge.ts)（createDocument/listDocuments/searchKnowledge/deleteDocument + 4 个类型，对齐后端 KnowledgeDocumentOut/KnowledgeSearchHit）。
  - [api/diagnosis.ts](file:///d:/code/medium/AIOps/frontend/src/api/diagnosis.ts) 新增 `exportRun(id, format)`，fetch+blob 下载，优先取服务端 Content-Disposition 文件名，失败抛错。待统一 build 验证类型。

## Task 4：前端引入 cytoscape 依赖
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 在 [frontend/package.json](file:///d:/code/medium/AIOps/frontend/package.json) 增加 `cytoscape`（运行时）与 `@types/cytoscape`（dev，TS 类型）。
  - 执行 `npm.cmd install`（在 `frontend/` 目录）确认 `package-lock.json` 同步更新。
  - 不引入 ECharts 或其他依赖。
- **Acceptance Criteria Addressed**: AC-3（前置）, NFR-5 依赖约束
- **Test Requirements**:
  - `rule` TR-4.1：`package.json` 含 cytoscape 与 @types/cytoscape；`npm.cmd install` 成功且 `node_modules/cytoscape` 存在。证据：install 输出 + 目录检查。
  - `rule` TR-4.2：未新增 ECharts 等其他运行时依赖。证据：package.json diff。
- **Completion Evidence**:
  - `npm.cmd install cytoscape` + `npm.cmd install -D @types/cytoscape` 均 exit 0（各 added 1 package）；package.json 现含 `cytoscape`（dependencies）与 `@types/cytoscape`（devDependencies）；未引入 ECharts。

## Task 5：前端数据处理页 ProcessingView.vue
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1
- **Description**:
  - 新增 [frontend/src/views/ProcessingView.vue](file:///d:/code/medium/AIOps/frontend/src/views/ProcessingView.vue)：数据集下拉（复用 `listDatasets`）→ 选中后展示三块：
    1. 数据质量报告：`getQuality(id)` → batches 表 + issues 表 + summary.disposition 徽章。
    2. 标准化指标样本：`getMetrics(id, {limit: 50})` → 指标明细表。
    3. 实体映射：调 Task 1 的 `getEntities(id)`（在 `api/datasets.ts` 增加对应函数与类型）→ external ↔ internal 映射表。
  - 空态提示（无数据集/无质量/无指标/无映射均不报错）。
  - 复用全局 `.panel`/`.tbl`/`.badge`/`.kv` 样式。
- **Acceptance Criteria Addressed**: AC-2, AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-5.1：选数据集后三块内容渲染；空数据显示空态不抛错。证据：浏览器走查截图。
  - `rule` TR-5.2：`api/datasets.ts` 新增 `getEntities` 与 `EntityMapping` 类型，调用路径 `/api/datasets/{id}/entities`。证据：build 通过 + 代码走查。
- **Completion Evidence**:
  - [ProcessingView.vue](file:///d:/code/medium/AIOps/frontend/src/views/ProcessingView.vue) 三面板（质量报告 batches/issues/summary、标准化指标样本、实体映射）均用真实数据渲染，空态不报错；浏览器走查 `/processing` PASS。
  - [api/datasets.ts](file:///d:/code/medium/AIOps/frontend/src/api/datasets.ts) 新增 `getEntities(id)` 与 `EntityMapping` 类型，调用 `/api/datasets/{id}/entities`；`vue-tsc` 类型检查通过（`npm.cmd run build` exit 0）。

## Task 6：前端业务拓扑页 TopologyView.vue（Cytoscape）
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 4
- **Description**:
  - 新增 [frontend/src/views/TopologyView.vue](file:///d:/code/medium/AIOps/frontend/src/views/TopologyView.vue)：
    1. 数据集下拉 → `getGraph(id)`：有快照则用 cytoscape 渲染（节点 label 取 entity_id 解析名或 entity_id，边 label 取 edge_type）；无快照（404 GRAPH_NOT_FOUND）则显示「触发图构建」按钮，调 `buildGraph(id)`，轮询任务完成后重新拉取图。
    2. 可选检测 run 下拉：列该数据集的 detection runs（复用 `api/detection` listRuns，前端按 dataset_version_id 过滤）→ 选中后调 `getRunResults`，将 `predicted_label=ANOMALOUS` 的 subject_id 集合与图节点 entity_id 匹配，高亮（加 class / 改颜色）。
  - cytoscape 初始化/销毁用 `onMounted`/`onUnmounted` 避免内存泄漏；加载失败（catch）显示错误提示不白屏（NFR-6）。
  - 节点可读名：若 `/graph` 返回的 node 无名称，前端可额外调 `getEntities` 做 id→external 映射（实现时确认 GraphNode 字段）。
- **Acceptance Criteria Addressed**: AC-3, NFR-6, AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-6.1：有图快照时画布渲染节点与边；无快照时构建按钮可用且构建后出图。证据：浏览器走查截图。
  - `rule` TR-6.2：选含异常的检测 run 后异常节点高亮（视觉可区分）。证据：浏览器走查截图。
  - `rule` TR-6.3：cytoscape 抛错时页面显示错误提示而非白屏。证据：代码走查（try/catch + 错误态）。
- **Completion Evidence**:
  - [TopologyView.vue](file:///d:/code/medium/AIOps/frontend/src/views/TopologyView.vue) 修复空 canvas bug（`graphLoading` 在 `await renderCytoscape()` 前置 false，保证 `.cy-canvas` 挂载后再初始化 cytoscape）；cytoscape 在 `onMounted`/`onUnmounted` 生命周期内创建/销毁，`try/catch` 包裹错误态（NFR-6），无 `console.log` 残留（grep 确认）。
  - 浏览器走查（生产 `:18080`）PASS：画布渲染 5 节点 4 边（3 层 canvas），选含异常的检测 run 后异常节点红色高亮（徽标「异常 5」）。

## Task 7：前端结果分析页 AnalysisView.vue
- **Status**: `completed`
- **Priority**: high
- **Depends On**: None
- **Description**:
  - 新增 [frontend/src/views/AnalysisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/AnalysisView.vue)：检测 run 下拉（`listRuns`）→ 选中后：
    1. 汇总：`getRun(id)` 的 `result_summary`（total/anomalous）；若含 precision/recall/f1/auc 字段则展示。
    2. 分布：`getRunResults(id)` 前端聚合 anomaly_score 分布（CSS 条形/表格）与 predicted_label 计数。
    3. 明细：结果列表（subject_name / 时间窗 / raw_score / anomaly_score / predicted_label 徽章）。
    4. 评价指标区域：若 result_summary 无 precision/recall/f1/auc，显示固定边界说明文案（当前数据集无标签列，对照与评价在离线测试侧完成），**不展示伪造数值**。
- **Acceptance Criteria Addressed**: AC-4, AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-7.1：汇总/分布/明细渲染正确；无评价指标时显示边界文案且无伪造数值。证据：浏览器走查截图。
- **Completion Evidence**:
  - [AnalysisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/AnalysisView.vue) 汇总 total=75 / anomalous=67 与 API `result_summary` 一致；anomaly_score 分布 + predicted_label 计数 + 75 条明细均渲染。
  - 评价指标区显示固定边界文案「当前数据集无标签列，Precision/Recall/F1/AUC 对照与评价在离线测试侧完成」，**无伪造数值**（D2 / AC-4）；浏览器走查 `/analysis` PASS。

## Task 8：前端知识库管理页 KnowledgeView.vue
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 3
- **Description**:
  - 新增 [frontend/src/views/KnowledgeView.vue](file:///d:/code/medium/AIOps/frontend/src/views/KnowledgeView.vue)：
    1. 导入表单：title / source / doc_type(select) / content(textarea) → `createDocument`，成功后刷新列表。
    2. 文档列表：`listDocuments` → 表（title/source/doc_type/chunk_count/created_at）+ 删除按钮（`deleteDocument`，确认后刷新）。
    3. 检索验证：query 输入框 + top_k → `searchKnowledge` → 命中片段列表（text/score/source/chunk_index）。
  - 错误态展示，空态提示。
- **Acceptance Criteria Addressed**: AC-5, AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-8.1：导入→列表出现→检索命中→删除后消失，四步链路状态一致。证据：浏览器走查。
- **Completion Evidence**:
  - [KnowledgeView.vue](file:///d:/code/medium/AIOps/frontend/src/views/KnowledgeView.vue) 四步链路全通：导入文档 → 列表出现（doc_id `kdoc_d644402d7aae490d9bb438f31bca6cc4`，chunk_count>0）→ 检索命中（top_k=10，含关键词片段 + score）→ 删除后列表与检索结果同步消失、重搜不再出现；浏览器走查 `/knowledge` PASS。

## Task 9：前端路由 + 导航集成 + 诊断导出按钮
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 5, Task 6, Task 7, Task 8, Task 2
- **Description**:
  - [router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts)：import 4 个新组件，新增 4 条路由 `/processing`、`/topology`、`/analysis`、`/knowledge`；现有 6 条不变。
  - [App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue)：导航栏新增 4 个 `RouterLink`（数据处理、拓扑、结果分析、知识库），保持现有顺序风格；现有 6 链接保留。
  - [DiagnosisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue)：在报告区域 panel-head 增加「导出报告」按钮组（Markdown / JSON），调 `exportRun`；仅当 detailReport 非空时可用；失败显示错误。
- **Acceptance Criteria Addressed**: AC-1, AC-7
- **Test Requirements**:
  - `rule` TR-9.1：4 条新路由渲染对应组件、导航 4 链接可见、原 6 链接保留。证据：浏览器走查截图。
  - `rule` TR-9.2：DiagnosisView 选有报告的 run → 点导出 → 文件下载且内容与页内 report 一致。证据：浏览器走查（下载文件内容比对）。
- **Completion Evidence**:
  - [router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts) 新增 4 条路由（/processing、/topology、/analysis、/knowledge），共 10 条；[App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue) 导航 10 个链接齐全（原 6 + 新 4）；走查全部 10 链接均渲染非空白、无应用级控制台报错。
  - [DiagnosisView.vue](file:///d:/code/medium/AIOps/frontend/src/views/DiagnosisView.vue) 报告区新增「导出报告」Markdown/JSON 按钮，调 `exportRun`；仅当 `detailReport` 非空时可用（无报告 run 按钮禁用）。走查：md 导出 200 + `text/markdown` + 附件 `diag_625d9483.md`（90348 字节，以「# 智能诊断报告」开头）；json 导出 200 + `application/json` + 附件 `diag_625d9483.json`（53119 字节）；phenomena/candidates/reasoning 与 `GET /runs/{id}` 逐字段一致。

## Task 10：验证、回归与文档同步
- **Status**: `completed`
- **Priority**: high
- **Depends On**: Task 1, Task 2, Task 3, Task 4, Task 5, Task 6, Task 7, Task 8, Task 9
- **Description**:
  - 后端：从 `backend/` 用 `.venv\Scripts\python.exe -m pytest` 跑全量，确认新增用例通过 + 无回归。
  - 前端：从 `frontend/` 用 `npm.cmd run build` 确认 exit 0（vue-tsc 类型检查通过）。
  - 浏览器走查 4 个新页面 + 诊断导出 + 现有 6 页无回归（本地 dev server 或容器，按环境可用选择）。
  - 文档同步：更新根 [README.md](file:///d:/code/medium/AIOps/README.md) M8 页面清单（当前只列 5 页，缺健康与新增 4 页）；如 backend/README 或 frontend 有页面清单也一并核对。
  - 记录 rubric AC-9 / AC-10 自评分与证据。
- **Acceptance Criteria Addressed**: AC-8, AC-9, AC-10
- **Test Requirements**:
  - `rule` TR-10.1：`npm.cmd run build` exit 0。证据：build 输出末行。
  - `rule` TR-10.2：后端 pytest 全量通过（含新增 entities/export 用例），无回归失败。证据：pytest 摘要行。
  - `rule` TR-10.3：现有 6 页功能无回归。证据：走查记录。
  - `rubric` TR-10.4：新页面风格一致性（AC-9），scale 1-5，threshold >=4；证据：4 页截图对比。
  - `rubric` TR-10.5：跨页产物可选性（AC-10），scale 1-5，threshold >=4；证据：走查全程无需复制 ID。
- **Completion Evidence**:
  - TR-10.1：`npm.cmd run build`（`vue-tsc -b && vite build`）exit 0，66 modules transformed，`index-BqjL77IJ.js 611kB`（仅 cytoscape 致包体 advisory warning，非错误）。
  - TR-10.2：后端全量 `pytest -q` **82 passed** in 47.46s（含 `test_datasets_entities.py` 3 例、`test_stage6_export.py` 6 例），无回归。
  - TR-10.3：现有 6 页（健康/任务/数据/检测/关联/诊断）走查无回归；根 [README.md](file:///d:/code/medium/AIOps/README.md) M8 行已列全 10 页（文档同步完成）。
  - TR-10.4（rubric **AC-9 风格一致性**）：自评 **5/5**（阈值 ≥4，通过）。4 个新页面全部复用全局 [style.css](file:///d:/code/medium/AIOps/frontend/src/style.css) 的 `.panel`/`.tbl`/`.badge`/`.kv` 类，未引入新 UI 框架或独立样式体系；布局/间距/配色/「下拉选 → 面板展示」交互模式与现有 6 页统一（走查 10 页对比无割裂）。
  - TR-10.5（rubric **AC-10 跨页可选性**）：自评 **5/5**（阈值 ≥4，通过）。数据处理页选数据集、拓扑页选数据集→选检测 run、结果分析页选检测 run 均为下拉；知识库导入/检索为表单；诊断页选 run 为下拉——全程无需手动复制 ID，与现有页面衔接一致。
