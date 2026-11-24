"""启动期数据库迁移。

- 全新库：直接 upgrade head 建表。
- 存量库（create_all 时代、无 alembic_version）：先 stamp 到基线版本认领，
  再顺序应用后续增量迁移，避免重复建表。

迁移与业务共用同一 engine/连接，保证 sqlite 内存库测试场景同样可用。
"""
import logging
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from .session import get_engine

logger = logging.getLogger(__name__)

BASELINE_REVISION = "0001_baseline"
_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _alembic_config() -> Config:
    return Config(str(_BACKEND_ROOT / "alembic.ini"))


def run_migrations() -> None:
    engine = get_engine()
    tables = set(inspect(engine).get_table_names())

    with engine.begin() as connection:
        cfg = _alembic_config()
        cfg.attributes["connection"] = connection

        if "alembic_version" not in tables and tables:
            logger.info(
                "检测到未纳入迁移管理的存量库（%d 张表），标记基线 %s 后应用增量迁移",
                len(tables),
                BASELINE_REVISION,
            )
            command.stamp(cfg, BASELINE_REVISION)

        command.upgrade(cfg, "head")

    logger.info("数据库迁移完成（%d 张表）", len(inspect(engine).get_table_names()))
