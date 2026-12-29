# AIOps 生产运维手册

下文 docker compose 命令在 deploy 目录执行；以 `deploy\` 开头的脚本路径从仓库根目录执行。端口示例按 .env.example，修改映射后应使用实际配置。

## 1. 首次部署

1. 准备配置：`copy deploy\.env.example deploy\.env`，逐项替换 `CHANGE_ME_*`（建议 `python -c "import secrets; print(secrets.token_urlsafe(24))"` 生成，且 MySQL/Redis/Qdrant 各处保持一致）。
2. 准备 TLS 证书：将正式证书放到 `deploy\certs\server.crt`、`server.key`（目录已 gitignore）。本地自签名可用任意工具的 `-addext "subjectAltName=DNS:localhost,IP:127.0.0.1"` 生成。
3. 确认嵌入模型目录 `deploy\models` 已就绪（容器只读挂载）。
4. 启动：`docker compose up -d`（seed 不再随启动执行）。
5. 健康检查：`curl https://localhost:8443/health`；自签名证书使用 `--cacert certs/server.crt` 指定信任证书。

## 2. 日常启停

| 操作 | 命令 |
|---|---|
| 启动全部 | `docker compose up -d` |
| 停止 | `docker compose down`（保留数据卷） |
| 查看状态 | `docker compose ps` |
| 重启后端 | `docker compose restart backend` |
| 查看日志 | `docker compose logs -f backend worker worker-ingestion maintenance` |

## 3. 数据初始化（按需）

```powershell
docker compose --profile seed run --rm seed
```

## 4. 备份与恢复

备份（MySQL 全量 + Qdrant 集合快照，保留 7 天）：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\scripts\backup.ps1 -KeepDays 7
```

建议用 Windows 任务计划程序每日执行一次。产物在 `deploy\backups\{mysql,qdrant}`。

恢复 MySQL：

```powershell
# 建议先停写
docker compose stop backend worker worker-control worker-ingestion worker-diagnosis maintenance task-metrics
# 解压后导入（PowerShell 不支持 < 重定向，交给 cmd 执行）
tar -xzf deploy\backups\mysql\aiops-<ts>.sql.gz -C $env:TEMP
cmd /c "docker exec -i -e MYSQL_PWD=<root密码> deploy-mysql-1 mysql -uroot aiops < %TEMP%\aiops-<ts>.sql"
docker compose start backend worker worker-control worker-ingestion worker-diagnosis maintenance task-metrics
```

恢复 Qdrant 快照：`PUT /collections/{collection}/snapshots/upload?priority=snapshot`，或参考官方文档从快照文件恢复。

## 5. 监控与告警

```powershell
docker compose --profile monitoring up -d
```

- Prometheus：`http://127.0.0.1:19090`，告警规则见 `deploy\monitoring\alerts.yml`（BackendDown / 5xx 比例 / 任务失败率 / LLM 错误率 / token 峰值）。
- 应用指标：`http://127.0.0.1:8000/metrics`（仅回环，生产只允许内网抓取）。
- 日志：`LOG_FORMAT=json`，Docker json-file 轮转 50MB×5；接入集中采集时按行解析 `timestamp/level/logger/message/request_id/task_id`。
- 跨进程任务指标：Prometheus 抓取 `task-metrics:9101/metrics`，包括全局 / 类型积压、最老排队任务、outbox 发布错误与过期租约。该指标读取数据库，不依赖单个 API 进程内存。LLM 的进程内指标尚未聚合全部 Worker。

## 6. 密钥轮换

- 应用 admin：登录后调用 `POST /api/auth/change-password`，同步更新 `.env` 的 `ADMIN_INITIAL_PASSWORD`（仅新库初始化用）。
- MySQL：`ALTER USER 'aiops'@'%' IDENTIFIED BY '<新密码>';`，同时更新 `.env` 的 `MYSQL_PASSWORD` 与 `DATABASE_URL`，再 `docker compose up -d backend worker worker-control worker-ingestion worker-diagnosis maintenance task-metrics`，使所有连接方加载新配置。
- Redis：更新 `REDIS_PASSWORD` 及三个连接串，对 redis 和上述全部应用服务执行 `docker compose up -d`。
- Qdrant：更新 `QDRANT_API_KEY`，对 qdrant 和上述全部应用服务执行 `docker compose up -d`。
- JWT：更新 `JWT_SECRET_KEY` 后重启 backend（已签发 token 全部失效）。

## 7. 升级与回滚

1. 升级前执行备份脚本。
2. 升级本轮任务治理前先排空旧任务、停止旧写入与所有旧 Worker，再拉取新代码 / 镜像，`docker compose up -d --build`；backend 自动执行 `0003_task_reliability` 迁移。历史 RUNNING 无租约、QUEUED 无 outbox，需在升级前处理，不能自动推断其副作用是否完成。
3. 确认 maintenance 与 control / ingestion / compute / diagnosis 四组队列 Worker 同时运行；仅重启 backend 和旧默认队列 Worker 不足以完成升级。
4. 回滚：先排空并停止新版写入与全部 Worker，再切回旧镜像；需要降级 schema 时先在备份副本验证迁移，不能丢弃仍待执行的 outbox。无法安全降级时恢复备份。
5. 发布前完成测试，部署后检查 `/health`、四组 Worker、维护进程及 exporter，再用受控合成任务核对受理、执行、终态与额度释放。

## 8. 常见故障

| 现象 | 排查 |
|---|---|
| 容器启动即退出 | `docker compose logs <svc>`；确认 `.env` 必填项齐全（缺失会直接报 required variable） |
| 502/504 | `docker compose ps` 看 backend healthy；`docker logs deploy-backend-1` |
| 登录 429 | 触发限流，等待 1 分钟；生产可按需调整 nginx `limit_req` |
| 浏览器证书告警 | 自签名证书，替换为正式证书并设 `FRONTEND_TLS_PORT=443` |
| 上传 413 | 检查 `client_max_body_size`（模板中 100m） |
| 提交 429 | 查看任务积压额度与 Retry-After；先排查 Worker 速度，避免反复创建新任务 |
| QUEUED 长时间不动 | 检查 maintenance、Redis、对应队列 Worker、outbox 错误；不要手动复制任务记录 |
| RUNNING 租约过期 | 检查数据库和 maintenance；恢复次数有限，旧 Worker 不应绕过 fenced commit |
| 导入返回 413 | 应用默认文件 64 MiB，HTTP 请求体另留 64 KiB 元数据；Nginx 上限更大不代表应用接受更大文件 |
