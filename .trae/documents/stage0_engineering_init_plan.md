# Stage 0：项目工程初始化 实施计划

> 对应文档：[2-5 开发顺序与阶段交付要求](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md) Stage 0；架构依据 [2-1](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-1总体技术架构与技术选型.md)；任务生命周期依据 [0-4](file:///d:/code/medium/AIOps/docs/Part-0-项目总体规范/0-4任务生命周期与统一错误处理规范_V0.3.md)；数据规范依据 [0-3](file:///d:/code/medium/AIOps/docs/Part-0-项目总体规范/0-3全局数据规范与数据标准化设计_V0.3.md)。

## 一、仓库调研结论

1. **当前仓库状态**：仅有设计文档（`docs/Part-0~2`）、原研究代码（`thesis-code/`，按 [1-4](file:///d:/code/medium/AIOps/docs/Part-1-原研究项目审计与算法资产梳理/1-4资产复用决策与项目可行性总结.md) 属只读备份，不纳入构建）、测试夹具（`docs/aiops_test_assets_v1/`，确定性场景 SC-001）。**尚无任何平台业务代码**，本阶段从零搭建骨架。
2. **架构已定**：模块化单体，FastAPI + SQLAlchemy 2.x 后端，Vue 3 + TS + Vite 前端，MySQL 8 + Redis + Celery + Qdrant 基础设施，Docker Compose 部署；全 Python 后端/算法/智能诊断。
3. **本阶段边界**（来自 2.5 Stage 0）：只建立**可运行的项目结构和基础服务**，验收标准为"前后端能正常启动；后端能完成一次基本异步任务的创建、执行和状态查询"。**不实现**业务页面、复杂任务管理、业务模块逻辑、LangGraph/算法依赖。
4. **环境**：本机 Python 3.12.4（文档标 3.11，3.12 兼容，语法按 3.11+ 写）、Node v22.14.0 / npm 10.9.2、Docker 29.8.2 / Compose v5.5.1，均就绪。
5. **用户约束（已确认）**：控制消耗、不防御性编程、不反复验证；遇到的问题记录复用；适当测试确认功能正常即可；LLM/Embedding 留接口后期实现；`thesis-code/` 只读不动。

## 二、要创建的目录与文件

在仓库根 `d:\code\medium\AIOps\` 下新增（**不修改** `docs/`、`thesis-code/`）：

```
backend/
  pyproject.toml                # 依赖与工具配置（pytest 等）
  requirements.txt              # 运行时依赖（Stage 0 精简，不含 torch/dgl/langgraph）
  .env.example                  # 配置样例（DB/Redis/端口等）
  README.md                     # 后端启动说明
  aiops_platform/
    __init__.py
    main.py                     # FastAPI 应用工厂 + 路由挂载 + 异常处理注册
    config.py                   # pydantic-settings 统一配置
    core/
      __init__.py
      ids.py                    # 统一 ID 生成（{prefix}_{uuid}，见 0.3 §2）
      time.py                   # UTC 时间工具（RFC3339）
      errors.py                 # 统一错误对象 + PlatformError（见 0.4 §6）
      enums.py                  # TaskStatus / TaskType / BusinessResultCode / ErrorCategory 枚举（见 0.4 §3、§6）
    db/
      __init__.py
      base.py                   # SQLAlchemy DeclarativeBase
      session.py                # engine + SessionLocal + get_db 依赖
      models.py                 # Stage 0 模型：TaskRun、TaskEvent（状态历史）
    tasks/
      __init__.py
      celery_app.py             # Celery 实例（broker=redis, backend=redis/db）
      base.py                   # 任务基类：状态写入、尝试记录、错误捕获
      sample.py                 # 示例任务 run_sample_task：PENDING→RUNNING→SUCCEEDED
    api/
      __init__.py
      deps.py                   # 公共依赖（DB session）
      routers/
        __init__.py
        health.py               # GET /health
        tasks.py                # POST /api/tasks 创建；GET /api/tasks/{id}；GET /api/tasks 列表
  tests/
    __init__.py
    conftest.py
    test_health.py
    test_task_lifecycle.py      # 示例任务创建→执行→状态查询
frontend/
  package.json
  vite.config.ts
  tsconfig.json
  index.html
  .env.example
  src/
    main.ts
    App.vue
    router/index.ts             # 基础路由：/ 健康 / /tasks
    api/client.ts               # fetch 封装 + 后端 baseURL
    api/tasks.ts                # 任务接口
    views/HealthView.vue
    views/TasksView.vue         # 创建任务 + 轮询查询状态（演示异步链路）
    components/...              # 极简，按需
deploy/
  docker-compose.yml            # mysql + redis（开发基础设施）+ backend/worker/frontend（全量部署用）
  backend.Dockerfile
  worker.Dockerfile             # 可与 backend 共用镜像，或单独
  frontend.Dockerfile
  nginx/default.conf            # 前端静态 + /api 反代
  .env.example
scripts/
  init-dev.ps1                  # Windows 下创建 venv / 装依赖 / 建表 的便捷脚本（可选）
.trae/documents/                # 本计划所在（已存在）
```

> 说明：后端模块包 `aiops_platform/modules/{data_ingestion,data_processing,detection,correlation,knowledge,diagnosis}` 本阶段**先建空 `__init__.py` 占位**，明确 M1–M6 的物理边界，供后续阶段填充，避免 Stage 1 再返工目录结构。不写业务逻辑。

## 三、实施步骤（依赖顺序）

1. **创建后端目录骨架与依赖清单**
   - 写 `pyproject.toml` / `requirements.txt`，依赖仅限：fastapi、uvicorn[standard]、sqlalchemy>=2、pymysql、cryptography、pydantic-settings、celery、redis、python-dotenv、pytest、httpx。**不引入** torch / dgl / pyg / langgraph / qdrant（后续阶段再加，避免 Stage 0 安装慢、版本冲突）。
   - 建虚拟环境 `.venv`（本机），安装依赖，确认 import 无错。

2. **统一配置与核心工具（core/）**
   - `config.py`：`Settings` 读环境变量，提供 `DATABASE_URL`、`REDIS_URL`、`CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND`、`APP_ENV`、CORS 等，带 `.env` 加载。
   - `ids.py`：`new_id(prefix)` 生成 `{prefix}_{uuid4}`（0.3 §2.1）；预留 UUIDv7 开关。
   - `time.py`：`utcnow()` 返回收尾 `Z` 的 RFC3339 字符串；解析工具。
   - `errors.py`：`PlatformError(error_code, category, message, retryable, details)` + FastAPI handler，返回统一 JSON（0.4 §6.3 字段）。
   - `enums.py`：`TaskStatus`（PENDING/QUEUED/RUNNING/RETRY_WAIT/CANCEL_REQUESTED/SUCCEEDED/PARTIAL_SUCCEEDED/FAILED/CANCELED/TIMED_OUT）、`TaskType`、`BusinessResultCode`、`ErrorCategory`（均按 0.4）。

3. **数据库层（db/）**
   - `base.py`：`DeclarativeBase`。
   - `session.py`：sync engine（SQLAlchemy 2.x）+ `SessionLocal` + `get_db` 依赖。选 sync 是为了与 Celery 共用模型、避免 async 池复杂度（符合"简单方案优先"）。
   - `models.py`：`TaskRun`（task_id 主键、task_type、status、business_result_code、input_refs/output_refs JSON、attempt_count、progress、error_summary、各时间戳、correlation_id）+ `TaskEvent`（状态变更历史：task_id、from_status、to_status、reason、occurred_at）。满足 0.4 §4.1/§4.3 的最小可追溯要求。
   - 提供 `create_all()` 建表入口（启动时或脚本调用）。

4. **Celery 任务层（tasks/）**
   - `celery_app.py`：Celery 实例，broker/backend 走配置。
   - `base.py`：任务装饰器/基类，封装"状态写库 + 事件记录 + 捕获 PlatformError 转 FAILED + 记录 attempt"。
   - `sample.py`：`run_sample_task(task_id)` —— 模拟耗时（sleep 1–2s），将任务 PENDING→RUNNING→SUCCEEDED，写入 `business_result_code=SAMPLE_DONE`，输出引用含一条示例文本。用于验证异步链路。
   - 注意 Windows 下 Celery worker 用 `--pool=solo`（prefork 不支持），在 README 注明。

5. **FastAPI 应用与 API（main.py + api/）**
   - `main.py`：`create_app()` 挂载路由、注册异常 handler、CORS、启动时建表（或显式调用）。
   - `routers/health.py`：`GET /health` 返回 `{status:"ok", app_env, time}`。
   - `routers/tasks.py`：
     - `POST /api/tasks`：创建一条 `TaskRun`（status=PENDING，类型可选，默认 SAMPLE），投递 Celery 任务，返回 `{task_id, status}`。
     - `GET /api/tasks/{task_id}`：查任务详情（含事件历史）。
     - `GET /api/tasks`：列表（limit/offset，最简）。
   - 区分"任务创建受理"与"执行结果"：创建接口返回 202，前端通过查询接口拿结果（0.4 §9）。

6. **前端骨架（frontend/）**
   - Vite + Vue 3 + TS + Vue Router，最小可运行。
   - `api/client.ts`：baseURL 指向后端（默认 `http://localhost:8000`），统一 fetch 封装。
   - 两个页面：`HealthView`（调 /health）、`TasksView`（点按钮创建任务 → 自动轮询 /api/tasks/{id} 展示状态流转与最终结果）。
   - 不做 UI 美化，能跑通链路即可。

7. **部署配置（deploy/）**
   - `docker-compose.yml`：mysql 8 + redis 7（开发必起），backend/worker/frontend 定义齐全（供 Stage 5 全量部署；本阶段不强求在容器内构建，可先注释或留 build 段）。
   - `backend.Dockerfile`、`frontend.Dockerfile`、`nginx/default.conf`（/api 反代到 backend:8000）。
   - `deploy/.env.example`。
   - 提供后端根 `.env.example`。

8. **最小测试与冒烟验证**
   - `tests/test_health.py`：健康检查 200。
   - `tests/test_task_lifecycle.py`：用 `task_always_eager=True` 或起内存 broker 模式，创建任务→断言状态最终 SUCCEEDED、事件历史存在、business_result_code 正确。验证"创建→执行→查询"闭环。
   - 不写穷举测试。

9. **启动说明（backend/README.md 简要）**
   - 起基础设施：`docker compose -f deploy/docker-compose.yml up -d mysql redis`
   - 后端：`.venv` 装依赖 → `uvicorn aiops_platform.main:app --reload`
   - Worker：`celery -A aiops_platform.tasks.celery_app worker --pool=solo --loglevel=info`
   - 前端：`npm install` → `npm run dev`
   - 验收动作：前端 Tasks 页创建任务 → 看到 RUNNING→SUCCEEDED 与结果。

## 四、依赖与注意事项

- **依赖最小化**：Stage 0 不装 torch/dgl/langgraph/qdrant-client，把重依赖推迟到对应阶段，保证本阶段安装快、不踩版本坑。后续阶段在各自计划里追加依赖。
- **sync vs async**：选 sync SQLAlchemy，FastAPI 中用 `Depends(get_db)`（FastAPI 会在线程池跑同步依赖）；Celery 任务直接用 `SessionLocal()`。简单且与 Celery 兼容。
- **Celery on Windows**：官方不正式支持 Windows，但 `--pool=solo` 可正常运行单进程开发；部署走 Linux 容器无此问题。README 注明。
- **配置与密钥**：所有连接串走环境变量，`.env` 不入仓库（加 `.gitignore`）；提供 `.env.example`。
- **测试夹具隔离**：后端代码与业务逻辑**不得读取** `docs/aiops_test_assets_v1/expected/`；该目录仅供测试脚本/离线评价读取。Stage 0 不涉及，但在工程约定里写明。
- **`thesis-code/` 只读**：不导入、不加入 Python 路径、不复制。Stage 2 再评估适配。
- **文档同步**：本阶段不改变任何 Part 0–2 的全局决策，无需修改设计文档；仅在出现实现与文档冲突时才同步（预计 Stage 0 无冲突）。

## 五、验收与验证

按 [2-5 Stage 0 验收](file:///d:/code/medium/AIOps/docs/Part-2-总体开发实施蓝图/2-5开发顺序与阶段交付要求.md) + 测试计划 Stage 0：

1. `docker compose` 起 mysql+redis 成功（容器健康）。
2. `uvicorn` 起后端，`GET /health` 返回 200。
3. `celery worker`（`--pool=solo`）启动，无导入错误。
4. `pytest` 通过（health + task lifecycle）。
5. 前端 `npm run dev` 启动，Tasks 页能创建任务并观察到状态从 PENDING→RUNNING→SUCCEEDED，最终展示 `business_result_code=SAMPLE_DONE` 与输出引用。
6. 任务状态变更有 `TaskEvent` 历史记录（通过 `GET /api/tasks/{id}` 可见）。

达到以上即视为 Stage 0 完成，停止扩展。

## 六、风险与应对

| 风险 | 应对 |
|---|---|
| Windows 下 Celery worker 行为异常 | 用 `--pool=solo`；测试用 eager 模式兜底，不依赖真 broker |
| MySQL 首启慢/密码问题 | `.env.example` 给默认弱口令（仅开发），compose healthcheck 就绪探针；后端启动时建表重试一次 |
| 依赖安装慢或冲突（国内网络） | 先精简依赖；如遇镜像问题用配置国内 pip 源（不修改全局，仅本仓库 `pip.conf`/环境） |
| 前端 npm 依赖体积大 | 仅装 vue/vue-router/vite/typescript 最小集，不引入 UI 库（后续需要再加） |
| 范围蔓延（提前写业务模块） | 严格按本计划：模块目录只放空 `__init__.py`，业务逻辑留到 Stage 1+ |

## 七、阶段完成后的同步检查

- 代码实现 ✅
- 设计文档：Stage 0 不涉及全局变更，无需改 `docs/`；若实际选型与 2.1 有出入（例如 sync SQLAlchemy），属于实现细节、不违反文档，不强制改文档，但会在阶段总结里注明。
- 部署/运行说明与实际配置一致（`backend/README.md` + `.env.example`）。
- 测试通过、无残留调试代码。
