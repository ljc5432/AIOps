# AIOps 智能故障诊断平台

基于 FastAPI + Vue 3 的智能故障诊断平台：从指标/日志数据导入，到异常检测、异常关联（根因定位）、智能诊断（知识库 + LLM 推理报告）的端到端 AIOps 工作台。

## 模块地图

| 模块 | 说明 | 主要位置 |
|------|------|----------|
| M1 数据处理 | 数据集导入、指标标准化、拓扑构建 | `backend/aiops_platform/modules/datasets/` |
| M2 异常检测 | 统计阈值检测，输出异常事件与预测标签 | `backend/aiops_platform/modules/detection/` |
| M3 服务拓扑 | 服务调用图与可达性 | `backend/aiops_platform/modules/graph/` |
| M4 异常关联 | 异常事件关联、根因候选排序 | `backend/aiops_platform/modules/correlation/` |
| M5 知识库 | runbook 语料向量化检索（Qdrant） | `backend/aiops_platform/modules/knowledge/` |
| M6 智能诊断 | LangGraph 诊断图，产出结构化报告 | `backend/aiops_platform/modules/diagnosis/` |
| M7 后端服务 | FastAPI 应用 + 任务编排（Celery） | `backend/aiops_platform/` |
| M8 前端工作台 | 健康 / 任务 / 数据 / 数据处理 / 检测 / 结果分析 / 关联 / 拓扑 / 知识库 / 诊断 / 智能对话 页面 | `frontend/` |

## 快速开始

### 方式一：Docker Compose 一键部署（推荐用于演示/验收）

```powershell
cd deploy
Copy-Item .env.example .env
docker compose up -d --build
```

启动后：前端 http://localhost:8080 ，后端 API 经 nginx 反代 `/api`。
首次启动会自动 seed 演示数据（预置数据集 + 知识库）。
详细配置、降级策略与常见问题见 [`deploy/README.md`](./deploy/README.md)。

### 方式二：本地开发

前置：本机运行 MySQL 8、Redis 7、Qdrant。

```powershell
# 后端
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.venv\Scripts\python.exe -m uvicorn aiops_platform.main:app --reload
# Celery worker（另开终端）
.venv\Scripts\python.exe -m celery -A aiops_platform.tasks.celery_app worker --pool=solo --loglevel=info
# 演示数据
.venv\Scripts\python.exe scripts\seed_demo_data.py

# 前端（另开终端）
cd frontend
npm.cmd install
npm.cmd run dev
```

前端 http://localhost:5173 （dev server 代理 `/api` → :8000）。

## 业务闭环

在前端依次操作即可走完完整链路（无需手动复制 ID 或调用原始 API）：

1. **数据**：导入预置数据集 `core_scenario`（或上传 CSV）
2. **检测**：选择数据集版本 → 触发异常检测 → 查看异常事件与预测标签
3. **关联**：选择检测运行 → 触发关联 → 查看根因候选排序
4. **诊断**：选择关联运行 → 触发诊断 → 查看诊断报告（现象/证据/候选/推理/待确认）
5. **对话**：进入「智能对话」→ 基于知识库 RAG 提问 → 流式回答并展示可追溯的引用来源

任务状态与运行记录可在「任务」页追溯。

## 文档索引

- 总体需求与开发任务书：`docs/AIOps智能故障诊断平台_项目总体需求与开发任务书_V2.0.docx`
- 开发顺序与阶段交付要求：[`docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md`](./docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md)
- 后端说明：[`backend/README.md`](./backend/README.md)
- 部署说明：[`deploy/README.md`](./deploy/README.md)
- 工程初始化计划：`.trae/documents/stage0_engineering_init_plan.md`
- 各阶段 spec/任务/评审：`.trae/specs/stage{1..7}_*/`

## 技术栈

FastAPI · SQLAlchemy 2.x · Celery · Vue 3 · Vite · TypeScript · MySQL 8 · Redis 7 · Qdrant · Nginx · Docker Compose

## 开发注意事项

- **Vite 配置文件优先级（重要）**：`frontend/` 下同时存在 `vite.config.ts`（源文件）与 `vite.config.js`（编译产物）。Vite 加载配置时 **`.js` 的优先级高于 `.ts`**，因此只修改 `vite.config.ts` 不会生效，必须同步修改 `vite.config.js`。典型场景：调整本地 dev server 的 `/api` 代理目标地址时，两个文件都要改，否则代理仍指向旧地址（表现为 dev 模式 `/api` 请求 `ECONNREFUSED` 或 500）。

## GitHub 托管与部署

请见 [GitHub 托管与部署说明](docs/GITHUB_DEPLOYMENT.md)。
