"""Explicit benchmark entry point; absent from the normal production application."""
import os
import platform
import hashlib
from pathlib import Path

if os.environ.get("APP_ENV") != "bench":
    raise RuntimeError("This entry point requires APP_ENV=bench and isolated infrastructure")

from aiops_platform import config  # noqa: E402

# Do not read a developer's .env, even when launched from the backend directory.
config.Settings.model_config = {**config.Settings.model_config, "env_file": None}
config.get_settings.cache_clear()
settings = config.get_settings()
smoke = os.environ.get("BENCH_SQLITE_SMOKE") == "1"
if smoke:
    if not settings.database_url.startswith("sqlite"):
        raise RuntimeError("SQLite smoke mode requires a SQLite database")
    # Reuse the application's test-only create_all path; migrations belong to the real stack.
    settings.app_env = "test"
elif not (settings.database_url.startswith("mysql") and settings.celery_broker_url.startswith("redis://")):
    raise RuntimeError("Capacity runs require the isolated MySQL/Redis benchmark stack")
native = os.environ.get("BENCH_NATIVE_THREADS") == "1"
if native:
    # Native integration probes use current model metadata; Linux compose tests migrations.
    settings.app_env = "test"
if settings.llm_api_key or settings.qdrant_api_key:
    raise RuntimeError("Benchmark process must not receive external API keys")
if settings.embedding_provider != "fake" or settings.auth_enabled:
    raise RuntimeError("Benchmark requires EMBEDDING_PROVIDER=fake and AUTH_ENABLED=false")

from aiops_platform.main import app  # noqa: E402
from aiops_platform.tasks.celery_app import celery_app  # noqa: E402

if smoke:
    celery_app.conf.update(task_always_eager=True, task_eager_propagates=True)


@app.get("/__bench__/info", include_in_schema=False)
def benchmark_info():
    backend = Path(__file__).resolve().parents[2]
    digest = hashlib.sha256()
    for path in sorted((backend / "aiops_platform").rglob("*.py")):
        digest.update(("backend/" + path.relative_to(backend).as_posix()).encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return {
        "benchmark_protocol": "aiops-concurrency-v1",
        "mode": "sqlite-eager-smoke" if smoke else "mysql-redis-celery",
        "db_pool_size": settings.db_pool_size,
        "db_max_overflow": settings.db_max_overflow,
        "celery_eager": celery_app.conf.task_always_eager,
        "sample_service_seconds": 1,
        "worker_concurrency_declared": os.environ.get("BENCH_WORKER_CONCURRENCY", "unspecified"),
        "worker_pool_declared": os.environ.get("BENCH_WORKER_POOL", "prefork"),
        "server_os": platform.system(),
        "resource_profile": os.environ.get("BENCH_RESOURCE_PROFILE", "compose-cpu2-mem2g-per-app"),
        "schema_setup": "create_all" if smoke or native else "alembic",
        "queue_profile": "control-ingestion-compute-diagnosis-v1",
        "task_backlog_global": settings.task_backlog_global,
        "task_backlog_per_user": settings.task_backlog_per_user,
        "task_backlog_per_type": settings.task_backlog_per_type,
        "task_lease_seconds": settings.task_lease_seconds,
        "task_heartbeat_seconds": settings.task_heartbeat_seconds,
        "external_llm": False,
        "ingress": "direct-api-no-nginx",
        "application_sha256": digest.hexdigest(),
    }
