"""pytest 公共配置：内存 sqlite + Celery eager 模式，不依赖外部基础设施。"""
import csv
import os
from pathlib import Path

# 必须在导入 aiops_platform 前设置，使配置与 engine 指向测试库
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["CELERY_BROKER_URL"] = "memory://"
os.environ["CELERY_RESULT_BACKEND"] = "cache+memory://"
os.environ["APP_ENV"] = "test"
# 业务用例默认关闭认证（匿名管理员放行）；认证行为由 test_auth_api.py 显式开启后验证
os.environ["AUTH_ENABLED"] = "false"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from aiops_platform.main import app  # noqa: E402
from aiops_platform.tasks.celery_app import celery_app  # noqa: E402

# 同步执行任务，便于在测试中断言最终状态
celery_app.conf.task_always_eager = True
celery_app.conf.task_eager_propagates = True


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


@pytest.fixture(scope="session")
def assets_dir() -> Path:
    """测试资产根目录（唯一允许读取 expected/ 的位置）。"""
    return Path(__file__).resolve().parents[2] / "docs" / "aiops_test_assets_v1"


@pytest.fixture(scope="session")
def rcaeval_tiny_dir() -> Path:
    """本地真实格式小样本夹具（从 RCAEval 真实字节抽取，不联网）。"""
    return Path(__file__).resolve().parent / "fixtures" / "rcaeval_tiny"


@pytest.fixture(scope="session")
def ensure_parquet_fixture(assets_dir: Path) -> Path:
    """生成 upload_sample.parquet 夹具（缺失时），仅用 pyarrow，不引入 pandas。"""
    target = assets_dir / "datasets" / "upload_formats" / "upload_sample.parquet"
    if not target.exists():
        import pyarrow as pa
        import pyarrow.parquet as pq

        src = target.with_suffix(".csv")
        rows: list[dict] = []
        with open(src, encoding="utf-8-sig", newline="") as f:
            for r in csv.DictReader(f):
                r["metric_value"] = float(r["metric_value"])
                rows.append(r)
        pq.write_table(pa.Table.from_pylist(rows), target)
    return target


@pytest.fixture(autouse=True)
def _clean_tables():
    """每个用例前清空所有表，保证 sqlite 单连接内存库的用例隔离。"""
    from aiops_platform.db.base import Base
    from aiops_platform.db.session import get_session_factory, init_db

    init_db()
    db = get_session_factory()()
    try:
        for table in reversed(Base.metadata.sorted_tables):
            db.execute(table.delete())
        db.commit()
    finally:
        db.close()
    yield
