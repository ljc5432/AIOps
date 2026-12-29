# AIOps 后端（FastAPI）

AIOps 智能故障诊断平台后端，基于 FastAPI + SQLAlchemy 2.x + Celery。
提供数据处理、异常检测、异常关联、智能诊断、知识库检索与任务编排能力。

## 模块地图

| 模块 | 路径 | 职责 |
|------|------|------|
| M1 数据处理 | `modules/datasets/` + `tasks/ingestion.py` | 数据集导入（预置 core_scenario / 上传 CSV）、指标标准化、拓扑构建 |
| M2 异常检测 | `modules/detection/` + `tasks/detection.py` | 统计阈值检测，输出异常事件与预测标签 |
| M3 服务拓扑 | `modules/graph/` + `tasks/graph_build.py` | 服务调用图（依赖方向 + 可达性） |
| M4 异常关联 | `modules/correlation/` + `tasks/correlation.py` | 异常事件关联、根因候选排序 |
| M5 知识库 | `modules/knowledge/` + `api/routers/knowledge.py` | 语料分块、嵌入、Qdrant 向量检索 |
| M6 智能诊断 | `modules/diagnosis/` + `tasks/diagnosis.py` | LangGraph 诊断图：现象→证据→候选→推理→报告 |
| M7 后端服务 | `main.py` + `api/routers/` | FastAPI 应用、路由、Pydantic schemas、任务状态机 |

## 目录结构

```
backend/
├── aiops_platform/
│   ├── api/              # 路由层：routers / schemas / deps / errors / client
│   ├── core/             # 枚举、ID 生成、异常、日志
│   ├── db/               # SQLAlchemy 模型、会话、建表
│   ├── modules/          # 业务模块 M1–M6
│   ├── tasks/            # Celery 任务（base/celery_app + 各业务任务）
│   ├── config.py         # 环境变量配置（pydantic-settings）
│   └── main.py           # FastAPI 入口 + 路由挂载 + lifespan
├── data/knowledge/runbooks/   # 知识库预置语料（5 篇 runbook）
├── scripts/              # 端到端冒烟、演示数据 seed 等脚本（不被 pytest 收集）
├── tests/                # pytest 测试（task_always_eager + 内存 sqlite，离线）
├── requirements.txt
└── .env.example
```

## 本地运行

前置：本机已运行 MySQL 8、Redis 7、Qdrant（或用 `deploy/docker-compose.yml` 起基础设施）。

```powershell
cd backend
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # 按需修改
.venv\Scripts\python.exe -m uvicorn aiops_platform.main:app --reload   # 后端 :8000
# 分别另开终端：维护进程、开发 Worker 与跨进程指标
.venv\Scripts\python.exe -m aiops_platform.tasks.maintenance --interval 0.5
.venv\Scripts\python.exe -m celery -A aiops_platform.tasks.celery_app worker -Q control,ingestion,compute,diagnosis --pool=solo --loglevel=info
.venv\Scripts\python.exe -m aiops_platform.tasks.metrics_exporter
```

健康检查：`GET http://localhost:8000/health`；OpenAPI：`/docs`。

上述 solo Worker 仅用于 Windows 本地功能开发，所有任务共用一个执行槽。容量评估使用 Linux 的四队列独立 prefork Worker；生产部署和迁移要求见 [并发治理](../docs/CONCURRENCY.md)。提交返回 202 表示任务已持久化受理，任务和 outbox 同事务提交，维护进程负责发布及恢复；没有维护进程时不会正常消费新提交。

## 演示数据

```powershell
.venv\Scripts\python.exe scripts\seed_demo_data.py
```

导入预置数据集 core_scenario + 知识库 runbooks（幂等，可重复执行）。

## 测试

```powershell
cd backend
.venv\Scripts\python.exe -m pytest -q
```

测试默认 `task_always_eager=True` + 内存 SQLite，**不依赖**真实 MySQL/Redis/Qdrant/网络 LLM，可离线运行。

## 降级策略（开箱可用）

- **LLM**：未设置 `LLM_API_KEY` 时，诊断自动降级为 `MockLLM`（离线跑通，reasoning 为模板文本）。
- **Embedding**：`EMBEDDING_PROVIDER` 控制——`fake` 离线伪嵌入（检索非空但无语义质量）、`sentence` 真实模型、`auto` 尝试真实失败降级 fake（本地默认）。部署模板配置真实模型，需准备模型文件；只验证流程时可显式使用 fake，详见 [部署手册](../deploy/README.md)。

## 工程约定

- 异步任务的业务写入走任务状态机（`tasks/base.py` 的 `execute_managed_task`），保证可追溯。
- 托管任务内的业务写入使用 `db.session.persist(db)`，不得自行 commit；结果、终态和额度释放由带租约检查的最终事务统一提交。
- 测试与真实运行数据隔离：测试用内存库，真实数据在 MySQL。
- 不读写 `docs/.../expected/`，不导入 `thesis-code/`。
- 业务代码（M1–M6）与集成/部署代码（M7/M8、`deploy/`）分层，改算法不影响部署配置。
