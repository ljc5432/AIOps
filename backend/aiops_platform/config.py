"""统一配置：从环境变量 / .env 读取。"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_env: str = "dev"
    app_name: str = "aiops-platform"
    app_version: str = "0.1.0"

    # 日志格式：text（本地可读）/ json（生产结构化，供日志采集）
    log_format: str = "text"

    database_url: str = "mysql+pymysql://aiops:aiops@localhost:3306/aiops?charset=utf8mb4"
    # 连接池：后端与 worker 各自持有一份，注意不超过 MySQL max_connections
    db_pool_size: int = 10
    db_max_overflow: int = 20
    db_pool_recycle: int = 1800
    db_pool_timeout: int = 5

    task_backlog_global: int = 100
    task_backlog_per_user: int = 60
    task_backlog_per_type: int = 50
    task_retry_after_seconds: int = 3
    task_lease_seconds: int = 30
    task_heartbeat_seconds: int = 5
    task_max_attempts: int = 3
    task_max_runtime_seconds: int = 600
    task_republish_seconds: int = 30
    task_publish_timeout_seconds: int = 2
    upload_max_bytes: int = 64 * 1024 * 1024
    ingestion_batch_size: int = 1000

    redis_url: str = "redis://localhost:6379/0"
    celery_broker_url: str = "redis://localhost:6379/1"
    celery_result_backend: str = "redis://localhost:6379/2"

    # 逗号分隔字符串：pydantic-settings 对 list 字段会把 .env 原始值当 JSON 解析，
    # 逗号串会触发 JSONDecodeError，故存为 str，用 property 切分。
    cors_origins: str = "http://localhost:5173,http://127.0.0.1:5173"

    backend_host: str = "0.0.0.0"
    backend_port: int = 8000

    # 原始上传文件暂存目录（相对仓库 backend/ 的路径或绝对路径）
    data_dir: str = "data/staging"
    # 预置数据集根目录（默认指向测试资产 datasets/；可指向其他本地数据集）
    preset_dataset_dir: str = "../docs/aiops_test_assets_v1/datasets"

    # ---- Stage 4：Qdrant 向量库 ----
    qdrant_url: str = "http://localhost:6333"
    qdrant_api_key: str = ""  # 本地 Qdrant 通常为空；云端部署时由环境注入
    qdrant_collection: str = "aiops_knowledge"

    # ---- Stage 4：本地 embedding（sentence-transformers）----
    # 提供者：fake（离线开箱，伪嵌入）/ sentence（真实）/ auto（尝试真实，失败降级 fake）
    embedding_provider: str = "auto"
    # 模型名（HuggingFace）或本地目录；首次使用会下载权重到本地缓存
    embedding_model: str = "BAAI/bge-small-zh-v1.5"
    # 若非空，优先从此本地路径加载模型权重（离线/无外网环境）
    embedding_model_path: str = ""
    embedding_dim: int = 512  # bge-small-zh-v1.5 输出维度
    embedding_batch_size: int = 32
    # 文档切分策略
    chunk_size: int = 512
    chunk_overlap: int = 64
    knowledge_top_k: int = 5
    # 检索相关度下限（余弦）。低于该分数的片段不进入 prompt，避免把无关内容交给大模型。
    # 实测（28 条评测集，按小节切块）：正例 top1 0.47~0.84，无关问题 0.26~0.53。
    # 注意 0.4~0.55 区间会与弱正例重叠（如「JVM 调参」0.53 vs 弱正例 0.47），
    # 单靠阈值无法区分「同领域但无答案」，该部分由 prompt 的「未覆盖」约束兜底。
    knowledge_min_score: float = 0.4
    # 相对阈值：只保留分数 >= top1 * ratio 的片段，用于裁掉「绝对分尚可但明显弱于首条」的尾部；
    # 0 表示关闭。实测 top1=0.74、第 4/5 条 0.58，取 0.85 可只保留前 3 条。
    knowledge_relative_score: float = 0.85
    # 相关性判定：阈值无法区分「同领域但知识库无答案」的问题，改用 LLM 判断片段能否支撑回答。
    # 仅在使用真实 LLM 时生效（MockLLM 离线模式自动跳过），判定失败时按可回答处理（fail-open）。
    knowledge_relevance_gate: bool = True
    # 多轮追问改写：结合历史把「它/这个……」等指代型短问改写为独立检索问句（需配置 LLM_API_KEY）
    chat_query_rewrite: bool = True

    # ---- 认证鉴权 ----
    # 关闭后所有接口匿名可访问（仅用于本地开发/自动化测试；生产必须开启）
    auth_enabled: bool = True
    jwt_secret_key: str = "change-me-in-production"
    jwt_expire_minutes: int = 720  # 12 小时
    # 首次启动时若 users 表为空，自动创建 admin 账号（密码应立即修改）
    admin_initial_password: str = "admin123"

    # ---- Stage 4：LLM（OpenAI 兼容接口，默认 DeepSeek）----
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: str = ""  # 不硬编码，由环境注入；为空时诊断可降级为 mock LLM
    llm_model: str = "deepseek-chat"
    llm_temperature: float = 0.2
    llm_timeout: int = 60
    llm_max_retries: int = 2

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def celery_conf(self) -> dict:
        return {
            "broker_url": self.celery_broker_url,
            "result_backend": self.celery_result_backend,
            "task_track_started": True,
            "task_acks_late": True,
            "worker_prefetch_multiplier": 1,
            "task_reject_on_worker_lost": True,
            "worker_cancel_long_running_tasks_on_connection_loss": True,
            "task_ignore_result": True,
            "broker_connection_timeout": self.task_publish_timeout_seconds,
            "broker_transport_options": {"socket_connect_timeout": self.task_publish_timeout_seconds,
                                         "socket_timeout": self.task_publish_timeout_seconds},
            "task_publish_retry": False,
            "task_soft_time_limit": self.task_max_runtime_seconds,
            "task_time_limit": self.task_max_runtime_seconds + self.task_lease_seconds,
            "task_default_queue": "control",
            "task_routes": {
                "ingestion.run_data_ingestion": {"queue": "ingestion"},
                "ingestion.run_graph_build": {"queue": "compute"},
                "detection.run_detection": {"queue": "compute"},
                "correlation.run_analysis": {"queue": "compute"},
                "diagnosis.run_analysis": {"queue": "diagnosis"},
            },
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
