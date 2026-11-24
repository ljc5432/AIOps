"""Alembic 环境：连接串与 metadata 均来自应用自身，避免两处配置漂移。"""
from logging.config import fileConfig

from alembic import context
from sqlalchemy import engine_from_config, pool

from aiops_platform.config import get_settings
from aiops_platform.db.base import Base
from aiops_platform.db import (  # noqa: F401  导入即注册全部模型到 Base.metadata
    models,
    models_conversation,
    models_correlation,
    models_data,
    models_detection,
    models_diagnosis,
    models_knowledge,
    models_user,
)

config = context.config
config.set_main_option("sqlalchemy.url", get_settings().database_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=config.get_main_option("sqlalchemy.url"),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    # 优先使用外部注入的连接（应用启动迁移时与业务共用同一 engine，
    # 对 sqlite 内存库尤其重要，否则 alembic 会在另一个空库上建表）。
    connection = config.attributes.get("connection")
    if connection is not None:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
