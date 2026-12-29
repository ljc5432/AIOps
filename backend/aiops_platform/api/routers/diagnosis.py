"""Stage 4 智能诊断 API：触发诊断、查询运行列表与详情（报告 + 工具调用）。

Stage 6 Task 2 新增报告文件导出端点（AC-6）：基于已存储的 DiagnosisRun.report
渲染，不重算、不调用 LLM、不修改表结构。
"""
import json

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ...core.enums import ErrorCategory, TaskType
from ...core.errors import PlatformError
from ...db.models_correlation import CorrelationRun
from ...db.models_diagnosis import DiagnosisRun
from ...db.session import get_db
from ...modules.diagnosis import render_report_markdown
from ..schemas import (
    DiagnosisRunCreate,
    DiagnosisRunDetailOut,
    DiagnosisRunListOut,
    DiagnosisRunOut,
    TaskRunOut,
)
from .tasks import dispatch_task
from ...tasks.submission import SubmissionContext, submission_context

router = APIRouter(prefix="/api/diagnosis", tags=["diagnosis"])


def _run_or_404(db: Session, diagnosis_run_id: str) -> DiagnosisRun:
    run = db.get(DiagnosisRun, diagnosis_run_id)
    if run is None:
        raise PlatformError(
            "DIAGNOSIS_RUN_NOT_FOUND",
            f"诊断运行不存在: {diagnosis_run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return run


@router.post("/runs", status_code=202, response_model=TaskRunOut)
def create_diagnosis_run(req: DiagnosisRunCreate, db: Session = Depends(get_db),
                         context: SubmissionContext = Depends(submission_context)):
    # 触发前预校验关联运行存在：不存在直接 404，不创建 TaskRun / 半完成记录（TR-6.3）
    crun = db.get(CorrelationRun, req.correlation_run_id)
    if crun is None:
        raise PlatformError(
            "CORRELATION_RUN_NOT_FOUND",
            f"关联运行不存在: {req.correlation_run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=404,
        )
    return dispatch_task(
        db,
        TaskType.DIAGNOSIS.value,
        {"correlation_run_id": req.correlation_run_id},
        dataset_version_id=crun.dataset_version_id,
        context=context,
    )


@router.get("/runs", response_model=DiagnosisRunListOut)
def list_runs(
    limit: int = Query(20, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    total = db.scalar(select(func.count()).select_from(DiagnosisRun)) or 0
    rows = db.scalars(
        select(DiagnosisRun).order_by(DiagnosisRun.created_at.desc()).offset(offset).limit(limit)
    ).all()
    return DiagnosisRunListOut(total=total, items=list(rows))


@router.get("/runs/{diagnosis_run_id}", response_model=DiagnosisRunDetailOut)
def get_run(diagnosis_run_id: str, db: Session = Depends(get_db)):
    run = _run_or_404(db, diagnosis_run_id)
    return DiagnosisRunDetailOut(run=run, report=run.report, tool_calls=run.tool_calls or [])


def _short_run_code(run_id: str) -> str:
    """从 diagnosis_run_id（形如 ``diag_<hex32>``）取短码（末 8 位 hex），用于导出文件名。"""
    tail = (run_id or "").split("_")[-1]
    return tail[-8:] if tail else "unknown"


@router.get("/runs/{diagnosis_run_id}/export")
def export_run(
    diagnosis_run_id: str,
    format: str = Query("md", description="导出格式：md（默认）或 json"),
    db: Session = Depends(get_db),
):
    """导出诊断报告为 Markdown 或 JSON 附件（AC-6 / NFR-4）。

    - run 不存在 → 404（DIAGNOSIS_RUN_NOT_FOUND）；
    - report 为空 → 409（DIAGNOSIS_REPORT_NOT_READY）；
    - format 非 md/json → 400（INVALID_EXPORT_FORMAT）；
    - 内容基于已存储的 DiagnosisRun.report，不重算、不调用 LLM。
    """
    run = _run_or_404(db, diagnosis_run_id)
    fmt = (format or "md").lower()
    if fmt not in ("md", "json"):
        raise PlatformError(
            "INVALID_EXPORT_FORMAT",
            f"不支持的导出格式: {format}（仅支持 md / json）",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=400,
        )
    report = run.report
    if not report:
        raise PlatformError(
            "DIAGNOSIS_REPORT_NOT_READY",
            f"诊断报告尚未生成或为空: {diagnosis_run_id}",
            category=ErrorCategory.VALIDATION_ERROR,
            http_status=409,
        )
    short = _short_run_code(diagnosis_run_id)
    if fmt == "json":
        body = json.dumps(report, ensure_ascii=False, indent=2)
        media_type = "application/json"
        filename = f"diag_{short}.json"
    else:
        body = render_report_markdown(report)
        media_type = "text/markdown"
        filename = f"diag_{short}.md"
    return Response(
        content=body,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
