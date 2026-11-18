"""Stage 0 示例任务：验证异步任务创建→执行→查询闭环。"""
import socket
import time

from sqlalchemy.orm import Session

from ..db.models import TaskRun
from .base import execute_managed_task
from .celery_app import celery_app


def _sample_business(db: Session, task: TaskRun) -> tuple[str, dict]:
    # 模拟耗时工作
    time.sleep(1.0)
    return "SAMPLE_DONE", {
        "message": "sample task completed",
        "worker": socket.gethostname(),
        "input_echo": task.input_refs,
    }


@celery_app.task(name="sample.run_sample_task")
def run_sample_task(task_id: str) -> dict:
    return execute_managed_task(task_id, _sample_business)
