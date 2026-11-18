# Stage 5：系统集成与部署交付 — Product Requirements Document

> 依据：[2-5 开发顺序与阶段交付要求](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md) Stage 5 与最终验收标准（2.5.7）。前序 Stage 0–4 已完成并通过独立评审，本阶段不新增 M1–M6 算法能力，聚焦集成、部署与闭环可演示。

## Overview

- **Summary**：将 Stage 0–4 已实现的 M1–M6 业务模块与 M7 后端服务、M8 前端工作台集成为一套**可独立部署、可通过前端连续操作完成完整业务闭环**（数据导入 → 异常检测 → 异常关联 → 智能诊断）的 AIOps 智能故障诊断平台，并交付部署说明与演示数据。
- **Purpose**：满足项目首期最终验收（2.5.7 第 7–9 项）：系统集成、独立部署、文档一致；解决当前「前端有关键流程断裂、容器未被真实拉起、文档过期、开箱无演示数据」等集成缺口。
- **Target Users**：演示/验收人员、部署运维人员、后续开发者。

## Goals

1. **前端业务闭环可连续操作**：在前端依次完成数据导入 → 检测 → 关联 → 诊断，每一步的产物在下一步以下拉/列表可选，状态可轮询、结果可展示、全链路可追溯，**无需手动复制 ID 或调用原始 API**。
2. **独立部署开箱可用**：`docker compose up -d --build` 一键拉起全栈（MySQL/Redis/Qdrant/backend/worker/frontend），所有服务健康，前端可访问；无 LLM key、无外网时默认降级跑通全链路。
3. **开箱有演示数据**：部署后自动导入预置数据集与知识库语料，无需手动准备即可演示。
4. **文档与代码一致**：更新过期文档，补齐部署说明，确保配置、部署与实际实现一致（2.5.5 强制要求）。
5. **真实容器端到端验证**：在容器环境内跑通一次完整业务链路，以真实 HTTP 请求证据（URL + 状态码 + 返回体）确认可用，不依赖「测试全绿」推断（吸取 Stage 4 教训）。

## Non-Goals

- **不新增/修改 M1–M6 的核心算法与表结构**：不改动检测、关联、诊断的业务逻辑与数据库 schema（硬约束，沿用前序阶段）。
- **不做 UI 视觉重构或引入新 UI 框架**：仅补齐功能断裂与基本交互，沿用现有样式基线。
- **不做生产级运维**：不引入监控告警、日志聚合、CI/CD、多副本/高可用、HTTPS 证书管理。
- **不要求演示环境具备真实 LLM key 或外网**：默认降级可用；真实模型作为可选项由文档说明。
- **不自动跑完检测/关联/诊断作为 seed**：演示数据仅导入数据与知识库，业务链路由演示者手动触发（避免伪造自动产物）。

## Background & Context

### 前序状态（已验证）

- Stage 1–4 代码就位：后端 7 条路由（health/tasks/datasets/detection/correlation/knowledge/diagnosis）全部挂载于 [main.py](file:///d:/code/medium/AIOps/backend/aiops_platform/main.py)；前端 6 个页面与路由齐全（[router/index.ts](file:///d:/code/medium/AIOps/frontend/src/router/index.ts)）。
- 测试：后端全量 **73 passed**（含 Stage 4 修复 D1/D2/D3 的回归），前端 `npm run build` exit 0。
- 活体环境（本机 .venv + 本地 MySQL/Redis/Qdrant）已验证关联/诊断页无报错，诊断可触发并 SUCCEEDED。

### 当前集成缺口（本阶段要解决，均有代码证据）

| # | 缺口 | 证据 | 影响 |
|---|------|------|------|
| G1 | 前端关联页**无法触发新关联**：[CorrelationView.vue](file:///d:/code/medium/AIOps/frontend/src/views/CorrelationView.vue) 仅列已有运行 + 「刷新」，空态提示「可通过 API 触发：POST /api/correlation/runs」（L127），无「选检测运行 → 触发关联」交互 | 业务闭环在「检测→关联」处断裂，用户必须跳出 UI 调 API |
| G2 | backend 镜像**不含 docs/**：[backend.Dockerfile](file:///d:/code/medium/AIOps/deploy/backend.Dockerfile) 仅 `COPY backend/`，而 [config.py](file:///d:/code/medium/AIOps/backend/aiops_platform/config.py) 默认 `preset_dataset_dir=../docs/aiops_test_assets_v1/datasets` | 容器内「导入预置数据集」必然因路径不存在而失败 |
| G3 | `deploy/.env.example` 仅 4 项（MySQL），compose 中 backend/worker 的 Qdrant/LLM/CORS 等**硬编码** | 部署无法通过 .env 配置 Stage 4 相关项；与 backend/.env.example 不一致 |
| G4 | **无容器启动后 seed 演示数据的机制**：DB 与 Qdrant 开箱为空 | 独立部署后无数据可演示，需手动逐步导入 |
| G5 | **文档过期**：[backend/README.md](file:///d:/code/medium/AIOps/backend/README.md) 仍写「Stage 0 工程骨架」「M1–M6 为占位」（L5、L17）；deploy 无 README；根目录无项目总 README | 违反 2.5.5 文档同步规范 |
| G6 | **全栈容器从未被真实拉起验证过**：compose 配置存在但未在容器内端到端跑通过 | 存在「配置看似正确但容器起不来/链路不通」的风险（2.5.7 第 8 项硬验收） |

### 已确认的范围决策（用户跳过逐项确认，按推荐方案采纳）

- **D1 部署验证**：做**真实全栈容器验证**。为避免与本机已占用的 3306/6379/6333/8000/8080 冲突，验证时 compose 使用**非冲突主机端口映射**（服务间仍走容器网络），不停止现有本地服务。
- **D2 演示数据**：**最小 seed**——部署后自动导入预置数据集 + 知识库语料；检测/关联/诊断由演示者手动触发。
- **D3 开箱模型**：**降级可用优先**——默认 MockLLM + FakeEmbedder，完全离线开箱跑通；文档说明如何开启真实 bge / LLM。

## Functional Requirements

- **FR-1**：前端关联页提供「选择检测运行 → 触发关联分析」交互，调用 `POST /api/correlation/runs` 返回 202，前端轮询任务至终止态并刷新运行列表（补齐 G1）。
- **FR-2**：跨页面流程衔接——数据集版本（数据页产物）在检测页可选、检测运行（检测页产物）在关联页可选、关联运行（关联页产物）在诊断页可选，全部以下拉/列表呈现，**无需手动复制粘贴 ID**。
- **FR-3**：检测结果页展示预测标签；当数据集含实际标签时，展示预测标签与实际标签的对照（2.5.7 第 3 项）。
- **FR-4**：Docker Compose 全栈（mysql/redis/qdrant/backend/worker/frontend）可一键 `build` + `up`，所有服务达到 healthy/running；前端 http 可访问、后端 `/health` 返回 200。
- **FR-5**：容器内置 `docs/aiops_test_assets_v1` 预置数据集（修 Dockerfile），使「导入预置数据集」在容器内可用（修 G2）。
- **FR-6**：部署后自动 seed：导入预置数据集（至少 core_scenario）+ 导入知识库语料（[backend/data/knowledge/runbooks/](file:///d:/code/medium/AIOps/backend/data/knowledge/runbooks)），开箱即有数据与知识（修 G4）。seed 幂等（重复执行不产生重复脏数据）。
- **FR-7**：无 `LLM_API_KEY`、无外网时，诊断降级为 MockLLM + FakeEmbedder 跑通并产出报告（business_result_code 合理、不抛错）；知识库检索在 FakeEmbedder 下可返回结果（修 G6 可演示性）。
- **FR-8**：部署配置通过 `deploy/.env` 注入——`deploy/.env.example` 覆盖 `backend/.env.example` 全部可配置项；compose 用 `${VAR}` 引用，不硬编码 Qdrant/LLM/CORS 等业务配置（修 G3）。
- **FR-9**：文档同步——更新 `backend/README.md`（移除 Stage 0 过期描述，反映 M1–M6 已实现）；新增 `deploy/README.md`（一键部署 + 配置 + 常见问题）；新增根目录 `README.md`（项目总览 + 快速开始）（修 G5）。
- **FR-10**：完成一次**真实容器内**端到端验证：容器环境中依次完成数据导入 → 检测 → 关联 → 诊断，每步保留 HTTP 证据（URL + 状态码 + 关键返回体），并在前端展示对应结果（修 G6）。

## Non-Functional Requirements

- **NFR-1**：不破坏现有 73 项后端测试（M1–M4 不回归）；不修改 M1–M4 表结构与核心业务逻辑。
- **NFR-2**：前端 `npm run build`（含 `vue-tsc`）exit 0。
- **NFR-3**：不引入新基础设施/新依赖（除非部署验证必需的极小补丁，且需在 spec 说明）。
- **NFR-4**：容器内端到端各步骤任务在可观测时间内完成（检测/关联/诊断任务状态可轮询到终止态）。
- **NFR-5**：seed 脚本不读写 `docs/.../expected/`，不导入 `thesis-code/`（沿用工程约定）。

## Constraints

- **Technical**：沿用现有栈（FastAPI + SQLAlchemy 2.x + Celery + Vue 3 + Vite + MySQL 8 + Redis 7 + Qdrant + Nginx），sync SQLAlchemy，不引入 async 重构。
- **Business**：严格遵循 2.5.4 范围控制——达到验收即停止，不扩展 P2 功能。
- **Dependencies**：本机为 Windows；Docker Desktop 可用。真实容器验证时 compose 主机端口需避开已占用端口（3306/6379/6333/8000/8080 被本地服务占用）。

## Assumptions

- Docker Desktop 在本机运行，可拉取 mysql/redis/qdrant/nginx/python/node 基础镜像（或已缓存）。
- 容器验证允许使用非默认主机端口（如 18080 前端、18000 后端直连、16333 Qdrant 等），不影响现有本地开发服务。
- 用户接受「默认降级可用」：开箱诊断 reasoning 为模板文本、检索为近似匹配；开启真实模型需按文档配置（可能需外网下载 bge 权重 + LLM key）。
- 检测/关联/诊断的算法质量不在本阶段验收范围（已在 Stage 2–4 验收），本阶段只验「链路在集成/部署环境下能跑通并展示」。

## Acceptance Criteria

### AC-1：前端关联页可触发新关联
- **Type**: `rule`
- **Given**: 存在至少一条已完成的检测运行
- **When**: 用户在关联页选择该检测运行并点击「触发关联」
- **Then**: 返回 202 + task_id，前端轮询至 SUCCEEDED，关联运行列表刷新出现新运行，点击可查看详情
- **Pass Condition**: 浏览器中观察到关联页有检测运行下拉 + 触发按钮，触发后列表新增一条且详情可正常渲染
- **Evidence**: 浏览器截图/Network 请求（POST /api/correlation/runs 202 → 轮询 GET /api/tasks/{id} SUCCEEDED → GET /api/correlation/runs 含新 id）

### AC-2：前端完整业务闭环可连续操作
- **Type**: `rule`
- **Given**: 系统已 seed 演示数据（或已导入数据+知识库）
- **When**: 依次在前端操作：数据页选预置数据集导入 → 检测页选该数据集触发检测 → 关联页选该检测运行触发关联 → 诊断页选该关联运行触发诊断
- **Then**: 每一步均以下拉/列表选择上一步产物，无需手动复制 ID；每步任务状态可轮询、结果可展示
- **Pass Condition**: 全程不离开前端、不调用原始 API、不复制粘贴 ID，完成四个阶段
- **Evidence**: 浏览器操作录屏/截图序列 + 各步 HTTP 状态码

### AC-3：检测结果展示预测标签与实际标签对照
- **Type**: `rule`
- **Given**: 选用的数据集含实际标签字段（ground truth）
- **When**: 检测运行完成并查看结果
- **Then**: 结果区展示预测标签，并在实际标签可用时展示预测 vs 实际对照
- **Pass Condition**: 检测结果页可见预测标签列；有标签数据集可见对照信息
- **Evidence**: 浏览器截图（检测结果区）或 API 返回体含 predicted/ground_truth 字段

### AC-4：Docker Compose 全栈一键启动且全部健康
- **Type**: `rule`
- **Given**: 已按 deploy/README 准备 .env
- **When**: 执行 `docker compose -f deploy/docker-compose.yml up -d --build`（使用非冲突主机端口）
- **Then**: mysql/redis/qdrant 健康，backend/worker 启动无导入错误，frontend 可访问
- **Pass Condition**: `docker compose ps` 全部服务 healthy/running；前端 URL 返回 200；`GET /health`（经 nginx /api 或直连）返回 200
- **Evidence**: `docker compose ps` 输出 + curl 前端 200 + curl /health 200

### AC-5：容器内置置数据集可用
- **Type**: `rule`
- **Given**: 全栈容器已启动
- **When**: 通过前端（或 API）导入预置数据集 core_scenario
- **Then**: 导入成功（200/202），无「路径不存在/文件找不到」错误，数据集版本出现在列表
- **Pass Condition**: 容器内 `POST /api/datasets/import`（或等价预置导入接口）返回成功，数据集列表含导入项
- **Evidence**: 容器内 HTTP 请求返回体 + docker 日志无路径错误

### AC-6：部署开箱有演示数据
- **Type**: `rule`
- **Given**: 全新容器首次启动后执行 seed（或启动自动 seed）
- **When**: 打开前端数据页与知识库
- **Then**: 数据页至少有一条预置数据集版本；知识库可检索到 runbooks 语料（top-k 非空）
- **Pass Condition**: 前端数据页列表非空；`GET /api/knowledge/search?q=...` 返回非空 items
- **Evidence**: 前端截图 + API 返回体（数据集列表 + 知识检索结果）

### AC-7：无 key 无外网时诊断降级跑通
- **Type**: `rule`
- **Given**: 容器未设置 `LLM_API_KEY`，且 embedding 走 FakeEmbedder（开箱默认）
- **When**: 触发一次诊断
- **Then**: 诊断任务 SUCCEEDED，产出报告含 AC-7 六字段（phenomena/candidates/evidence/reasoning/uncertainty/to_confirm），不抛错
- **Pass Condition**: `GET /api/diagnosis/runs/{id}` 含完整 report，status=SUCCEEDED，无 500
- **Evidence**: 容器内诊断详情 API 返回体

### AC-8：部署配置经 .env 注入且完整
- **Type**: `rule`
- **Given**: `deploy/.env.example` 与 `backend/.env.example`
- **When**: 对比两者可配置项，并检查 compose 中 backend/worker 环境变量
- **Then**: `deploy/.env.example` 覆盖 backend 全部可配置项；compose 用 `${VAR:-default}` 引用，无硬编码业务配置（Qdrant URL/LLM/CORS 等）
- **Pass Condition**: 文本比对 deploy/.env.example ⊇ backend/.env.example 的变量名；compose grep 无硬编码的 `http://qdrant` 等业务值写死在 environment 段（改由变量注入）
- **Evidence**: diff/grep 结果

### AC-9：文档与代码一致
- **Type**: `rule`
- **Given**: 代码已就位
- **When**: 检查文档
- **Then**: `backend/README.md` 不含「Stage 0 骨架/M1–M6 占位」等过期描述；`deploy/README.md` 存在且含一键部署步骤；根目录 `README.md` 存在
- **Pass Condition**: grep backend/README 无过期关键句；deploy/README.md 与根 README.md 文件存在
- **Evidence**: grep 输出 + 文件存在性

### AC-10：真实容器内端到端跑通全链路
- **Type**: `rule`
- **Given**: 全栈容器运行 + 已 seed
- **When**: 在容器环境（经前端或 API）依次执行：导入数据 → 检测 → 关联 → 诊断
- **Then**: 四步全部成功，每步 HTTP 状态码正确，最终诊断报告生成，前端展示对应结果
- **Pass Condition**: 四步均有 HTTP 证据（URL + 状态码 + 关键返回体），前端四页均展示正确结果
- **Evidence**: 端到端执行日志（含每步 curl/Invoke-WebRequest 输出）+ 前端截图

### AC-11：现有测试不回归 + 前端构建通过
- **Type**: `rule`
- **Given**: 本阶段改动完成
- **When**: 运行 `backend/` pytest 与 `frontend/` npm build
- **Then**: 后端测试全绿（≥73 passed，不减少）；前端 build exit 0
- **Pass Condition**: pytest 输出全绿；`npm run build` 无类型错误、生成 dist
- **Evidence**: pytest 末尾输出行 + npm build 退出码

### AC-12：前端跨页面流程连贯性
- **Type**: `rubric`
- **Dimension**: 四阶段在前端的操作连贯性与反馈清晰度
- **Scale**: 1-5
- **Anchors**: 1 = 多处需手动复制 ID 或跳出 UI 调 API，流程断裂；3 = 主链路可在前端走完，但部分步骤反馈弱/选择不直观；5 = 四阶段下拉选择顺滑、状态轮询反馈清晰、结果展示完整，无需离开前端
- **Pass Threshold**: >= 3
- **Evidence**: 浏览器走查记录（AC-2 的操作过程观察）

### AC-13：部署说明可读性
- **Type**: `rubric`
- **Dimension**: deploy/README 从零到跑通的清晰度
- **Scale**: 1-5
- **Anchors**: 1 = 步骤缺失/矛盾，无法照做跑通；3 = 主步骤齐全但缺常见问题/配置说明，勉强可跑通；5 = 环境要求、一键命令、配置项、端口、降级/开启真实模型、常见问题均清晰，新手可照做跑通
- **Pass Threshold**: >= 3
- **Evidence**: 独立评审者照文档执行的结果

## Open Questions

- 无。用户跳过逐项确认，已按推荐方案（D1 真实容器验证 / D2 最小 seed / D3 降级可用优先）记录为 Assumptions。若实施中遇到环境阻塞（如 Docker 不可用、镜像拉取失败），将作为 blocked 项提出。
