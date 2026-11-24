"""Prometheus 指标导出。"""
from fastapi import APIRouter
from fastapi.responses import Response
from prometheus_client import CONTENT_TYPE_LATEST

from ...core.metrics import render_metrics

router = APIRouter(tags=["system"])


@router.get("/metrics", include_in_schema=False)
def metrics():
    return Response(content=render_metrics(), media_type=CONTENT_TYPE_LATEST)
