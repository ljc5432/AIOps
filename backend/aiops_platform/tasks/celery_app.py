"""Celery 实例。broker/backend 走配置。"""
from celery import Celery

from ..config import get_settings

settings = get_settings()

celery_app = Celery("aiops_platform")
celery_app.conf.update(**settings.celery_conf)

# 注册任务模块（放在末尾以避免循环导入）
from . import sample  # noqa: E402,F401
from . import ingestion  # noqa: E402,F401
from . import detection  # noqa: E402,F401
from . import correlation  # noqa: E402,F401
from . import diagnosis  # noqa: E402,F401
