"""健康检查。"""
from fastapi import APIRouter

from ...config import get_settings
from ...core.time import to_rfc3339, utcnow

router = APIRouter(tags=["system"])


@router.get("/health")
def health():
    s = get_settings()
    return {"status": "ok", "app_env": s.app_env, "app": s.app_name, "time": to_rfc3339(utcnow())}
