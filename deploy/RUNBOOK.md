# AIOps 生产运维手册

## 1. 首次部署

1. 准备配置：`copy deploy\.env.example deploy\.env`，逐项替换 `CHANGE_ME_*`（建议 `python -c "import secrets; print(secrets.token_urlsafe(24))"` 生成，且 MySQL/Redis/Qdrant 各处保持一致）。
2. 准备 TLS 证书：将正式证书放到 `deploy\certs\server.crt`、`server.key`（目录已 gitignore）。本地自签名可用任意工具的 `-addext "subjectAltName=DNS:localhost,IP:127.0.0.1"` 生成。
3. 确认嵌入模型目录 `deploy\models` 已就绪（容器只读挂载）。
4. 启动：`docker compose up -d`（seed 不再随启动执行）。
5. 健康检查：`curl -k https://127.0.0.1:18443/health`。

## 2. 日常启停

| 操作 | 命令 |
|---|---|
| 启动全部 | `docker compose up -d` |
| 停止 | `docker compose down`（保留数据卷） |
| 查看状态 | `docker compose ps` |
| 重启后端 | `docker compose restart backend` |
| 查看日志 | `docker compose logs -f backend worker` |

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
docker compose stop backend worker
# 解压后导入（PowerShell 不支持 < 重定向，交给 cmd 执行）
tar -xzf deploy\backups\mysql\aiops-<ts>.sql.gz -C $env:TEMP
cmd /c "docker exec -i -e MYSQL_PWD=<root密码> deploy-mysql-1 mysql -uroot aiops < %TEMP%\aiops-<ts>.sql"
docker compose start backend worker
```

恢复 Qdrant 快照：`PUT /collections/{collection}/snapshots/upload?priority=snapshot`，或参考官方文档从快照文件恢复。

## 5. 监控与告警

```powershell
docker compose --profile monitoring up -d
```

- Prometheus：`http://127.0.0.1:19090`，告警规则见 `deploy\monitoring\alerts.yml`（BackendDown / 5xx 比例 / 任务失败率 / LLM 错误率 / token 峰值）。
- 应用指标：`http://127.0.0.1:18000/metrics`（仅回环，生产只允许内网抓取）。
- 日志：`LOG_FORMAT=json`，Docker json-file 轮转 50MB×5；接入集中采集时按行解析 `timestamp/level/logger/message/request_id/task_id`。

## 6. 密钥轮换

- 应用 admin：登录后调用 `POST /api/auth/change-password`，同步更新 `.env` 的 `ADMIN_INITIAL_PASSWORD`（仅新库初始化用）。
- MySQL：`ALTER USER 'aiops'@'%' IDENTIFIED BY '<新密码>';`，同时更新 `.env` 的 `MYSQL_PASSWORD` 与 `DATABASE_URL`，最后 `docker compose up -d backend worker`。
- Redis：更新 `REDIS_PASSWORD` 及三个连接串，重启 `redis`、`backend`、`worker`。
- Qdrant：更新 `QDRANT_API_KEY`，重启 `qdrant`、`backend`、`worker`。
- JWT：更新 `JWT_SECRET_KEY` 后重启 backend（已签发 token 全部失效）。

## 7. 升级与回滚

1. 升级前执行备份脚本。
2. 拉取新代码 / 新镜像，`docker compose up -d --build`；Alembic 迁移在 backend 启动时自动执行。
3. 回滚：切回上一版本代码或镜像 tag，`docker compose up -d`；如迁移不可逆，用备份恢复数据库。
4. 发布前后各跑一次 `docker exec deploy-backend-1 pytest -q` 与 `/health` 检查。

## 8. 常见故障

| 现象 | 排查 |
|---|---|
| 容器启动即退出 | `docker compose logs <svc>`；确认 `.env` 必填项齐全（缺失会直接报 required variable） |
| 502/504 | `docker compose ps` 看 backend healthy；`docker logs deploy-backend-1` |
| 登录 429 | 触发限流，等待 1 分钟；生产可按需调整 nginx `limit_req` |
| 浏览器证书告警 | 自签名证书，替换为正式证书并设 `FRONTEND_TLS_PORT=443` |
| 上传 413 | 检查 `client_max_body_size`（模板中 100m） |
