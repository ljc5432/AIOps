# 部署说明（Docker Compose）

全栈部署：MySQL 8 + Redis 7 + Qdrant + FastAPI + 四组分队列 Celery Worker + 独立维护进程 / 任务指标 + Nginx 前端。

本轮升级必须同步执行数据库迁移并启动 maintenance、worker-control、worker-ingestion、worker（compute）、worker-diagnosis 和 task-metrics。先排空并停止旧任务和旧 Worker，再部署；详见 [运行手册](RUNBOOK.md) 与 [并发治理](../docs/CONCURRENCY.md)。

## 环境要求

- Docker Desktop（含 Docker Compose v2）
- 默认各服务内存配额合计约 10 GiB，宿主机还需为系统与构建预留空间；小机器应统一调整队列、进程数和配额后重新测量，不能沿用默认容量结论。
- 首次构建需拉取基础镜像（python:3.12-slim / node:20-alpine / mysql:8 / redis:7 / qdrant / nginx），需外网；之后可离线
- 后端镜像使用 CPU Torch，首次构建需下载较大依赖，耗时受网络影响；二次构建可命中缓存。

## 一键部署

```powershell
cd deploy
Copy-Item .env.example .env      # 按需修改配置（见下）
docker compose up -d --build
```

启动完成后（`.env` 默认启用 TLS，自签名证书需浏览器放行）：

- 前端：https://localhost:<FRONTEND_TLS_PORT>（配置示例为 8443）
- 后端 API（经 nginx 反代）：https://localhost:<FRONTEND_TLS_PORT>/api/...
- 后端直连（仅回环，调试）：http://127.0.0.1:18000
- 健康检查：https://localhost:<FRONTEND_TLS_PORT>/health（HTTP 侧同样可访问）
- 指标：http://127.0.0.1:18000/metrics（仅内网抓取）
- 接口文档：`APP_ENV=prod` 时已关闭 `/docs` 与 `/openapi.json`

业务接口默认要求登录（`AUTH_ENABLED=true`），首次账号由 `ADMIN_INITIAL_PASSWORD` 创建。

演示数据不再随启动导入，需要时执行 `docker compose --profile seed run --rm seed`（见「演示数据」）。

查看状态与日志：

```powershell
docker compose ps              # 所有服务应为 healthy / running
docker compose logs -f backend
docker compose logs -f worker
docker compose logs seed        # 演示数据导入日志
```

停止与清理：

```powershell
docker compose down             # 停止并删除容器（保留数据卷）
docker compose down -v          # 同时删除数据卷（清空 MySQL/Qdrant 数据）
```

## 端口冲突处理

默认主机端口：MySQL 3306、Redis 6379、Qdrant 6333、后端 8000（仅回环）、前端 8080 与 TLS 443。
若本机已占用（如本地开发服务），在 `deploy/.env` 中改用非冲突端口：

```env
MYSQL_HOST_PORT=13306
REDIS_HOST_PORT=16379
QDRANT_HOST_PORT=16333
BACKEND_HOST_PORT=18000
FRONTEND_PORT=18080
FRONTEND_TLS_PORT=18443
```

改后访问 https://localhost:18443 。除前端外，其余端口均只绑定 `127.0.0.1`。

## 配置项（deploy/.env）

`deploy/.env.example` 覆盖后端全部可配置项。关键项：

| 变量 | 默认 | 说明 |
|------|------|------|
| `DATABASE_URL` | `mysql+pymysql://aiops:CHANGE_ME_STRONG_PASSWORD@mysql:3306/aiops` | 必须替换密码；容器内使用服务名 `mysql` |
| `CELERY_BROKER_URL` | `redis://:CHANGE_ME_STRONG_REDIS_PASSWORD@redis:6379/1` | 必须替换密码；容器内使用服务名 `redis` |
| `QDRANT_URL` | `http://qdrant:6333` | 容器内用容器名 `qdrant` |
| `CORS_ORIGINS` | `http://localhost:8080,https://localhost:8443` | 前端地址（同源反代时通常无需改） |
| `FRONTEND_TLS_PORT` | `8443` | 前端 HTTPS 宿主机端口，80 端口跳转目标 |
| `TLS_CERT_DIR` | `./certs` | 证书目录，需含 `server.crt` / `server.key` |
| `EMBEDDING_PROVIDER` | `fake` | 见下「降级策略」 |
| `LLM_API_KEY` | 空 | 为空时诊断降级 MockLLM |
| `PRESET_DATASET_DIR` | `/docs/aiops_test_assets_v1/datasets` | 预置数据集在镜像内的路径 |

> 容器内 `DATABASE_URL` / `CELERY_*` / `QDRANT_URL` 必须指向**容器名**（mysql/redis/qdrant），不要改成 localhost。

## 降级策略（开箱可用 vs 开启真实模型）

部署默认**开箱即可演示**（无需 LLM key、无需外网下载模型）：

- **LLM 降级**：`LLM_API_KEY` 为空 → 诊断用 `MockLLM`，仍产出完整报告（现象/候选/证据/推理/待确认），但 reasoning 为模板文本。
- **Embedding 降级**：`EMBEDDING_PROVIDER=fake` → 用确定性伪嵌入，知识库检索返回非空但无语义排序质量。

开启真实模型（可选，需外网 + 可选 LLM key）：

```env
EMBEDDING_PROVIDER=sentence      # 首次启动下载 bge-small-zh-v1.5 权重（约 100MB）
LLM_API_KEY=sk-xxx               # 你的 DeepSeek / OpenAI 兼容 key
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-chat
```

> 设为 `sentence` 后若模型下载失败，后端启动可能卡住；无外网环境请保持 `fake`。

## 演示数据

`seed` 默认不随 `up` 执行，需要时显式运行：

```powershell
docker compose --profile seed run --rm seed
```

导入：

1. 预置数据集 `core_scenario`（指标/日志/事件/清单/拓扑）+ 构建服务图
2. 知识库 5 篇 runbook 语料（向量化写入 Qdrant）

幂等：重复执行不产生重复数据。如需清空后重新 seed：

```powershell
docker compose down -v            # 清空数据卷
docker compose up -d             # 重建空库
docker compose --profile seed run --rm seed
```

## 验证部署

> 以下示例按 `.env.example` 的 TLS 端口 8443；本仓库实际 `.env` 为 18443，请按实际值替换。自签名证书需加 `-k`。

```powershell
# 1. 服务健康
docker compose ps

# 2. 前端可访问
curl.exe -k https://localhost:8443            # 应返回 200

# 3. 后端健康（健康端点在根路径 /health）
curl.exe -k https://localhost:8443/health     # 应返回 200 + {"status":"ok"}

# 4. worker 已注册诊断任务（日志应含 diagnosis.run_analysis）
docker compose logs worker | Select-String "diagnosis"

# 5. 登录后访问业务接口（token 从 /api/auth/login 获取）
$body = '{"username":"admin","password":"<ADMIN_INITIAL_PASSWORD>"}'
$token = (curl.exe -s -k -X POST -H "Content-Type: application/json" --data-binary $body https://localhost:8443/api/auth/login | ConvertFrom-Json).access_token
curl.exe -s -k -H "Authorization: Bearer $token" https://localhost:8443/api/datasets
```

## 常见问题

**Q: 端口被占用，启动失败？**
A: 见上「端口冲突处理」，在 `.env` 改 `*_HOST_PORT` / `FRONTEND_PORT`。

**Q: 前端打开空白或 /api 请求 404？**
A: 确认 `docker compose ps` 中 frontend/backend 均 running；nginx 把 `/api/` 反代到 `backend:8000`，前端构建时 `VITE_API_BASE` 为空走相对路径。若直连后端（:8000）调用 API，请用 `http://localhost:8000`。

**Q: 触发检测/关联/诊断后任务一直 QUEUED？**
A: 通常是 worker 未启动或未注册任务。`docker compose logs worker` 查看：
- 若报 `Received unregistered task`：worker 镜像未含最新代码，`docker compose build --no-cache worker` 重建。
- 若 worker 没启动：`docker compose up -d worker`。

**Q: 诊断报告 reasoning 是模板文本？**
A: 正常——未配置 `LLM_API_KEY` 时走 MockLLM。按「开启真实模型」配置 key 后重启 backend/worker。

**Q: 知识库检索结果不相关？**
A: `EMBEDDING_PROVIDER=fake` 下是伪嵌入，仅保证非空；设为 `sentence` 启用真实语义检索。

**Q: seed 失败 / 数据没导入？**
A: `docker compose logs seed` 查看错误。常见：Qdrant 未就绪（seed 依赖 backend healthy，backend 依赖 qdrant healthy，应已就绪）、MySQL 连接失败。确认 `docker compose ps` 全部 healthy 后 `docker compose up seed` 重跑（幂等）。
