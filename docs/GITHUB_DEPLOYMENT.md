# GitHub 托管与部署

本仓库保存源码、配置模板和公开/合成测试夹具。GitHub 上的私有代码仓库本身不会运行整套系统。

## 运行 AIOps

需要一台能够运行 Docker Engine 与 Compose v2 的机器；首次可先在本机验证，再迁移到服务器。

1. 克隆仓库，在 `deploy` 目录将 `.env.example` 复制为 `.env`。
2. 在目标机器生成独立的 MySQL、Redis、Qdrant、JWT 和初始管理员密码，并替换全部 `CHANGE_ME` 占位符。数据库和 Redis 连接 URL 中的密码也要同步更新，特殊字符须做 URL 编码。
3. 按 `deploy/nginx/default.conf.template` 准备 TLS 证书和私钥到 `deploy/certs`，或通过 `TLS_CERT_DIR` 指向机器上的证书目录。证书私钥不要提交。
4. 仅验证功能时，可在 `.env` 设置 `EMBEDDING_PROVIDER=fake` 并清空 `EMBEDDING_MODEL_PATH`；这使用伪嵌入，不能作为真实检索效果展示。使用真实检索时，单独准备模型权重并设置挂载路径。模型权重不在仓库中。
5. 执行 `docker compose up -d --build`，通过 `docker compose ps` 和 `/health` 检查服务；需要演示数据时再执行 `docker compose --profile seed run --rm seed`。
6. 对公网展示前设置域名、有效 HTTPS 证书与防火墙，保持认证开启。MySQL、Redis、Qdrant 和后端直连端口保持回环绑定，通过 Nginx 访问。

现有 Compose 将 MySQL、Qdrant 和上传数据保存为卷；服务器部署时还应安排备份、恢复验证和日志保留。详细说明见 [Compose 部署文档](../deploy/README.md) 与 [运维手册](../deploy/RUNBOOK.md)。

## GitHub 的作用

- GitHub Actions 当前用于后端测试和前端构建，不会自动部署服务器。
- 如需持续部署，需要先有服务器，再配置部署工作流、受限的部署身份和 GitHub Environment/Actions Secrets；不要把真实密钥写进 YAML 或前端变量。
- GitHub Pages 用于静态站点，不能运行本项目的 FastAPI、Celery、MySQL、Redis 与 Qdrant 服务。即使只托管前端，也需要单独部署后端并配置 HTTPS、跨域和鉴权。

## 隐私边界

不提交 `.env`、证书、模型、数据库、日志、备份、上传文件和个人开发记录。`.env.example` 中的值仅作示例，真实 API Key 只配置在后端运行环境。提交前检查 `git diff --cached --name-only` 与变更内容；`.gitignore` 不会自动移除已跟踪文件，也不会清除旧提交。

官方参考：[GitHub Pages](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages)、[Actions Secrets](https://docs.github.com/en/actions/security-for-github-actions/security-guides/using-secrets-in-github-actions)、[清除历史敏感数据](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository)。
