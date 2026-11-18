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

    database_url: str = "mysql+pymysql://aiops:aiops@localhost:3306/aiops?charset=utf8mb4"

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
        }


@lru_cache
def get_settings() -> Settings:
    return Settings()
