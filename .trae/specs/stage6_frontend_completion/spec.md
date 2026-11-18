# Stage 6（首期）：前端页面补全与诊断报告导出 — Product Requirements Document

> 依据：[2-3 核心功能模块与开发任务分配](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-3核心功能模块与开发任务分配.md) §2.3.9（M8 前端工作台 9 页定义）与 [2-1 总体技术架构](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-1总体技术架构与技术选型.md)（Cytoscape.js 拓扑选型）。前序 Stage 0–5 已完成并通过独立评审，本阶段为第二期首个切片：补全 M8 缺失的 4 个页面 + 诊断报告文件导出，不新增 M1–M6 算法能力。

## Overview

- **Summary**：补全蓝图 M8 定义的 9 个前端页面中当前缺失的 4 页（数据处理、业务拓扑、结果分析、知识库管理），并为智能诊断报告增加文件导出（Markdown / JSON）能力，使前端工作台覆盖蓝图要求的全部页面。
- **Purpose**：当前前端仅有 6 个视图（健康/任务/数据/检测/关联/诊断），与蓝图 §2.3.9 要求的 9 页存在 4 页缺口；诊断报告只能在页内查看，无法导出归档。本阶段补齐这一交付缺口，且不越界改动 M1–M6 核心逻辑。
- **Target Users**：演示/验收人员、平台使用者（运维/SRE）、后续开发者。

## Goals

1. **M8 页面全覆盖**：前端 9 页全部可从导航访问，路由可达，蓝图 §2.3.9 定义的 4 个缺失页面具备真实业务交互（非静态占位）。
2. **复用既有后端能力**：4 个新页面尽可能复用现有 `/api/datasets`、`/api/detection`、`/api/knowledge` 端点；仅新增必要的只读端点（实体映射列表、报告导出），不新增写路径、不改表结构。
3. **诊断报告可导出**：诊断运行报告可导出为 Markdown 或 JSON 文件，内容与详情页展示的 `report` 完全一致，不重算、不调用 LLM、不伪造。
4. **不破坏已交付内容**：现有 6 页与全链路（数据→检测→关联→诊断）功能不受影响；前端构建、后端测试全量通过。

## Non-Goals

- **不修改 M1–M6 表结构与核心业务逻辑**：不改动检测/关联/诊断业务函数与数据库 schema（硬约束，沿用全项目）。
- **不在业务侧新增在线评价指标计算**：`compute_metrics` 仅在离线测试侧调用（core_scenario 无标签列），检测任务 `result_summary` 仍只存 `{total, anomalous}`；结果分析页如实展示可得内容并标注评价边界，沿用 Stage 5 已评审通过的范围收敛决策。
- **不引入 ECharts**：蓝图技术选型含 ECharts，但本期 4 页用现有原生表格 + CSS 轻量可视化即可达到"展示"目的；仅拓扑页硬性引入 Cytoscape.js。ECharts 留待后续确有图表需求时引入。
- **不做多用户/权限/压力测试/安全审计**（P2，不在本期）。
- **不做算法增强**（CTRE-VCRH / RAMS-GAD 触发条件未满足，不在本期）。
- **不做 UI 视觉重构**：沿用现有 [style.css](file:///d:/code/medium/AIOps/frontend/src/style.css) 样式基线，新页面风格与现有 6 页一致。

## Background & Context

### 前序状态（已验证，本会话内调研）

- 前端现有 6 页 + 6 条路由（[router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts)、[App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue)），导航仅 6 个链接。
- 前端依赖（[package.json](file:///d:/code/medium/AIOps/frontend/package.json)）：仅 `vue` / `vue-router`，**未引入** cytoscape / echarts。
- 后端 7 条路由已挂载（health/tasks/datasets/detection/correlation/knowledge/diagnosis）。
- 可复用 API 已确认：
  - `datasets`：`GET /api/datasets`（列表）、`/{id}`（版本）、`/{id}/quality`（质量报告：batches/issues/summary）、`/{id}/metrics`（标准化后指标）、`/{id}/graph`（图快照 nodes/edges）、`POST /{id}/graph`（触发构建）—— 见 [datasets.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/datasets.py)。
  - `detection`：`GET /api/detection/runs`、`/runs/{id}`、`/runs/{id}/results`（含 raw_score/anomaly_score/predicted_label/subject_name）—— 见 [detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/detection.py)。
  - `knowledge`：`POST /api/datasets`... 即 `POST /api/knowledge/documents`（导入，表单字段 content）、`GET /documents`（列表）、`GET /search?q=`（检索）、`DELETE /documents/{id}`（删除）—— 见 [knowledge.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/knowledge.py)。前端尚无 `api/knowledge.ts`。
  - `diagnosis`：`GET /api/diagnosis/runs/{id}` 返回 `{run, report, tool_calls}`，`report` 已持久化在 `DiagnosisRun.report`（[diagnosis.py](file:///d:/code/medium/AIOps/backend/aiops_platform/api/routers/diagnosis.py)），但**无导出端点**。
- 检测 `result_summary` 现状：仅 `{"total": N, "anomalous": M}`（[tasks/detection.py](file:///d:/code/medium/AIOps/backend/aiops_platform/tasks/detection.py) L84）；`compute_metrics`（[evaluation.py](file:///d:/code/medium/AIOps/backend/aiops_platform/modules/detection/evaluation.py)）仅测试侧调用，业务侧不落库。

### 蓝图 9 页对照（§2.3.9）

| # | 页面 | 现状 | 本阶段 |
|---|------|------|--------|
| 1 | 数据管理 | ✅ DataView | — |
| 2 | 数据处理 | ❌ 缺 | 新增 `/processing` |
| 3 | 业务拓扑 | ❌ 缺 | 新增 `/topology`（Cytoscape） |
| 4 | 异常检测 | ✅ DetectionView | — |
| 5 | 结果分析 | ❌ 缺 | 新增 `/analysis` |
| 6 | 异常关联 | ✅ CorrelationView | — |
| 7 | 知识库管理 | ❌ 缺 | 新增 `/knowledge` |
| 8 | 智能诊断 | ✅ DiagnosisView | 加导出按钮 |
| 9 | 任务管理 | ✅ TasksView | — |

### 已确认的范围决策

- **D1 依赖引入**：仅新增 `cytoscape`（拓扑页硬性依赖）；不引入 ECharts，结果分析页用原生表格/CSS 条形展示。
- **D2 评价指标**：不新增业务侧在线计算；结果分析页展示 `result_summary`（total/anomalous）+ 结果明细中的分数/标签，并对 Precision/Recall/F1/AUC 区域标注"当前数据集无标签列，对照与评价在离线测试侧完成"。若 `result_summary` 未来含指标字段则自动展示（兼容）。
- **D3 报告导出实现位置**：后端新增只读端点 `GET /api/diagnosis/runs/{id}/export?format=md|json`（非纯前端拼接），保证可被 API 复用、内容与服务端 `report` 一致；基于已存储 `report` 渲染，不重算、不调 LLM。
- **D4 数据处理页实体关联**：新增只读端点 `GET /api/datasets/{id}/entities` 返回 `EntityMapping` 列表（external_entity_id → entity_id / entity_type），不改表、不写库。
- **D5 拓扑异常高亮**：拓扑页可选关联一个检测 run（限定同一数据集），将检测结果中 `predicted_label=ANOMALOUS` 的 `subject_id` 与图节点 `entity_id` 匹配后高亮；无检测 run 时正常展示拓扑。

## Functional Requirements

- **FR-1**：新增「数据处理」页 `/processing`：选择数据集后展示 ① 数据质量报告（批次列表、质量问题明细、汇总 disposition：OK/PARTIAL/BLOCKED）；② 标准化后指标样本（前 N 条 MetricRecord，含 entity/metric/value/time）；③ 实体映射列表（external_entity_id ↔ entity_id/type）。无数据时给出空态提示，不报错。
- **FR-2**：新增「业务拓扑」页 `/topology`：选择数据集后，若存在图快照则用 Cytoscape.js 渲染 nodes/edges（节点显示可读名称、边显示关系类型）；若无图快照则提示并提供「触发图构建」按钮（调 `POST /{id}/graph`，轮询任务完成后刷新）；可选关联一个同数据集的检测 run，将异常节点高亮显示。
- **FR-3**：新增「结果分析」页 `/analysis`：选择检测 run 后展示 ① 汇总（total/anomalous，来自 result_summary）；② 异常分数（anomaly_score）与预测标签（predicted_label）分布；③ 检测结果明细列表（subject/时间窗/raw_score/anomaly_score/predicted_label）；④ 评价指标区域：若 result_summary 含 precision/recall/f1/auc 则展示，否则显示固定边界说明文案（当前数据集无标签列，对照在离线测试侧完成）。
- **FR-4**：新增「知识库管理」页 `/knowledge`：① 导入文档表单（title / source / doc_type / content，调 `POST /api/knowledge/documents`）；② 文档列表（调 `GET /documents`，显示 title/source/doc_type/chunk_count/created_at，支持删除）；③ 检索验证（输入 query，调 `GET /search?q=`，展示命中片段 text/score/source/chunk_index）。
- **FR-5**：诊断报告导出：后端新增 `GET /api/diagnosis/runs/{diagnosis_run_id}/export?format=md|json`，基于已存储 `DiagnosisRun.report` 渲染；`format=json` 返回原 report JSON，`format=md`（默认）渲染为结构化 Markdown；响应带 `Content-Disposition` 附件头；run 不存在返回 404，report 为空返回 409/明确错误码。
- **FR-6**：DiagnosisView 报告区域增加「导出报告」按钮（Markdown / JSON 可选），点击下载文件，文件名含 diagnosis_run_id 短码；导出失败时显示错误，不影响详情展示。
- **FR-7**：导航与路由集成：[App.vue](file:///d:/code/medium/AIOps/frontend/src/App.vue) 导航栏新增 4 个页面入口（数据处理、拓扑、结果分析、知识库），[router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts) 新增 4 条路由；现有 6 页路由与导航保持不变。

## Non-Functional Requirements

- **NFR-1**：前端 `npm.cmd run build`（含 `vue-tsc -b` 类型检查）exit 0，无新增类型错误。
- **NFR-2**：后端新增端点（`/entities`、`/export`）有 pytest 覆盖，离线执行（`task_always_eager=True` + 内存 sqlite）通过；全量 pytest 无回归。
- **NFR-3**：4 个新页面复用全局 [style.css](file:///d:/code/medium/AIOps/frontend/src/style.css) 的 `.panel` / `.tbl` / `.badge` / `.kv` 等类，视觉风格与现有 6 页一致，不引入新 UI 框架。
- **NFR-4**：报告导出内容与诊断详情页 `report` 字段逐字段一致，不新增、不篡改、不调用 LLM 重新生成。
- **NFR-5**：新增后端代码不改 M1–M6 表结构、不改检测/关联/诊断核心业务函数，仅新增只读路由与纯渲染函数。
- **NFR-6**：Cytoscape 加载失败（如网络/依赖问题）时拓扑页给出明确错误提示，不导致整页白屏。

## Constraints

- **Technical**：Vue 3 + TypeScript + vue-router 4；后端 FastAPI + SQLAlchemy；前端构建用 `npm.cmd`（PowerShell 5 下不用 `npm.ps1`）；pytest 从 `backend/` 目录用 `d:\code\medium\AIOps\backend\.venv\Scripts\python.exe -m pytest` 跑。
- **Business**：不伪造数据、不伪造证据；评价指标边界必须透明标注，不得让用户误以为平台已在线计算 Precision/Recall/F1/AUC。
- **Dependencies**：新增前端依赖仅 `cytoscape`（含其 `@types/cytoscape` 用于 TS 类型）；不新增其他运行时依赖。

## Assumptions

- 图节点 `GraphNode.entity_id` 与检测结果 `DetectionResult.subject_id` 均为内部 `ent_` 前缀 ID，可直接匹配高亮（已由 detection 路由的 EntityMapping 解析逻辑佐证）。
- `DiagnosisRun.report` 在 run 成功时为非空 dict（Stage 4 已保证），导出端点只需处理"report 为 None"的边界。
- 现有 6 页不依赖待新增的路由/组件，新增不会引发循环依赖。

## Acceptance Criteria

### AC-1：4 个新页面路由可达且导航可见
- **Type**：`rule`
- **Given**：前端构建成功并运行
- **When**：访问 `/processing`、`/topology`、`/analysis`、`/knowledge`，并查看顶部导航栏
- **Then**：4 个路由均渲染对应页面组件（非 404/空白），导航栏出现「数据处理」「拓扑」「结果分析」「知识库」4 个链接，现有 6 页链接仍在
- **Pass Condition**：4 条新路由渲染正常 + 导航 4 个新链接可见 + 原 6 链接保留
- **Evidence**：浏览器走查截图 + router/index.ts / App.vue diff

### AC-2：数据处理页展示质量/指标/实体映射
- **Type**：`rule`
- **Given**：存在一个已导入数据集（含质量记录与指标）
- **When**：进入数据处理页并选择该数据集
- **Then**：页面展示 ① 质量报告（batches + issues + summary.disposition）；② 指标样本列表；③ 实体映射列表（来自 `/entities` 端点）
- **Pass Condition**：三块内容均有数据渲染；空数据集时显示空态提示不抛错
- **Evidence**：浏览器走查 + `/api/datasets/{id}/entities` 返回 200 的 curl/请求证据

### AC-3：业务拓扑页 Cytoscape 渲染 + 构建 + 异常高亮
- **Type**：`rule`
- **Given**：存在一个数据集，可选是否已有图快照、是否有检测 run
- **When**：进入拓扑页选择数据集
- **Then**：有图快照时 Cytoscape 画布渲染出节点与边；无图快照时显示「触发图构建」按钮且点击后任务完成刷新出图；选择一个含异常的检测 run 后，异常节点被高亮（视觉可区分）
- **Pass Condition**：图渲染成功 / 构建可用 / 高亮生效 三态均可观察
- **Evidence**：浏览器走查截图（含高亮态）

### AC-4：结果分析页展示分数/标签/明细并标注评价边界
- **Type**：`rule`
- **Given**：存在一个已完成的检测 run
- **When**：进入结果分析页选择该 run
- **Then**：展示 total/anomalous 汇总、异常分数与预测标签分布、结果明细列表；评价指标区域显示边界说明文案（"当前数据集无标签列，对照与评价在离线测试侧完成"），不展示伪造的 precision/recall 数值
- **Pass Condition**：汇总/分布/明细均渲染；评价区域文案准确且无伪造指标
- **Evidence**：浏览器走查截图

### AC-5：知识库管理页导入/列表/检索/删除可用
- **Type**：`rule`
- **Given**：后端 knowledge 路由可用（FakeEmbedder 降级或真实 embedder）
- **When**：进入知识库管理页，执行导入→列表查看→检索→删除
- **Then**：导入后列表出现新文档（chunk_count>0）；检索输入 query 后返回命中片段；删除后列表与检索结果不再含该文档
- **Pass Condition**：四步操作链路全通且状态一致
- **Evidence**：浏览器走查 + API 返回证据

### AC-6：后端报告导出端点正确返回文件
- **Type**：`rule`
- **Given**：存在一个 report 非空的诊断 run
- **When**：请求 `GET /api/diagnosis/runs/{id}/export?format=md` 和 `?format=json`
- **Then**：md 返回 `text/markdown` 附件、json 返回 `application/json` 附件，均带 `Content-Disposition`；内容与 `GET /runs/{id}` 的 `report` 字段一致；不存在的 run 返回 404；report 为空返回明确错误
- **Pass Condition**：两种格式内容正确 + 头正确 + 边界错误码正确 + 内容与详情 report 一致
- **Evidence**：pytest 用例（离线）断言状态码/头/内容一致性 + 命令输出

### AC-7：前端导出按钮可下载且内容一致
- **Type**：`rule`
- **Given**：DiagnosisView 选中一个有报告的诊断 run
- **When**：点击「导出报告」选择 Markdown 或 JSON
- **Then**：浏览器下载文件，文件名含 run 短码；文件内容与详情页展示的报告一致
- **Pass Condition**：文件成功下载 + 内容与页内 report 一致
- **Evidence**：浏览器走查（下载文件存在且内容比对）

### AC-8：不破坏现有功能 + 构建/测试通过
- **Type**：`rule`
- **Given**：本期改动完成
- **When**：运行前端 build 与后端全量 pytest，并走查现有 6 页
- **Then**：`npm.cmd run build` exit 0；后端 pytest 新增用例通过且全量无回归；现有数据/检测/关联/诊断/任务/健康页功能正常
- **Pass Condition**：build exit 0 + pytest 全绿（含新增）+ 现有 6 页无回归
- **Evidence**：build 输出 + pytest 输出摘要 + 走查记录

### AC-9：新页面与现有风格一致性
- **Type**：`rubric`
- **Dimension**：新页面与现有 6 页的视觉/交互风格一致性
- **Scale**：1-5
- **Anchors**：1 = 风格割裂，引入新样式体系或新 UI 框架；3 = 基本复用全局样式但有明显不一致细节；5 = 完全复用 style.css 类，布局/间距/配色/交互模式与现有页面统一
- **Pass Threshold**：>= 4
- **Evidence**：4 个新页面截图对比现有页面

### AC-10：前端业务流程完整性
- **Type**：`rubric`
- **Dimension**：跨页面产物可选性（无需手动复制 ID）
- **Scale**：1-5
- **Anchors**：1 = 新页面需手动粘贴 ID 才能操作；3 = 部分下拉可选、部分仍需手动 ID；5 = 新页面的数据集/检测 run 等选项均以下拉/列表呈现，与现有页面衔接，全程无需复制 ID
- **Pass Threshold**：>= 4
- **Evidence**：浏览器走查（拓扑页选数据集→选检测 run；结果分析页选检测 run；数据处理页选数据集 均为下拉）

## Open Questions

- [x] D1–D5 范围决策已在 Background 中确认（仅引入 cytoscape、不做在线评价、后端导出、新增 /entities 只读端点、拓扑高亮联动检测 run）。
- [ ] 无未决问题；若实现中发现图节点无可读名称（entity_id 为 hex），拓扑页需通过 EntityMapping 解析为 external_entity_id——实现阶段确认 `GraphNode` 是否已有名称字段，必要时在 `/graph` 响应中补充解析（仍只读、不改表）。
