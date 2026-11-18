"""Stage 4 Task 9 HTTP 级端到端冒烟辅助：seed / serve / cleanup。

用法（从 backend 目录）::

    .venv\\Scripts\\python.exe scripts\\api_smoke.py seed     # 灌入关联运行 + 导入语料到真实 Qdrant，打印 CRUN_ID
    .venv\\Scripts\\python.exe scripts\\api_smoke.py serve    # 以 eager 模式启动后端（:8010），读同一份 DB + Qdrant
    .venv\\Scripts\\python.exe scripts\\api_smoke.py cleanup  # 删临时库 + Qdrant smoke 集合

serve 进程不导入 e2e 模块（避免其顶层删库），只在本文件顶层固定 env，与 seed 共享 DB/集合。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

_HERE = Path(__file__).resolve()
_BACKEND = _HERE.parents[1]
sys.path.insert(0, str(_BACKEND))

DB_PATH = _BACKEND / "data" / "e2e_smoke.db"
COLLECTION = "aiops_knowledge_smoke"
QDRANT_URL = "http://127.0.0.1:6333"


def _apply_env() -> None:
    os.environ["DATABASE_URL"] = f"sqlite:///{DB_PATH.as_posix()}"
    os.environ["QDRANT_COLLECTION"] = COLLECTION
    os.environ["QDRANT_URL"] = QDRANT_URL
    os.environ.pop("LLM_API_KEY", None)  # 强制 mock LLM，离线可跑


_apply_env()  # 在任何 aiops 导入前固定配置


def cmd_seed() -> None:
    # 导入 e2e 模块复用 seed/import（其顶层会清旧库 + 设置相同 env）
    import scripts.e2e_stage4_smoke as e2e
    from aiops_platform.db.session import get_session_factory, init_db

    init_db()
    qdrant = e2e.get_qdrant_client()
    try:
        qdrant.delete_collection(e2e.SMOKE_COLLECTION)
    except Exception:
        pass
    store = e2e.QdrantVectorStore(client=qdrant, collection_name=e2e.SMOKE_COLLECTION)
    emb = e2e.get_embedder()
    db = get_session_factory()()
    try:
        crun = e2e._seed_correlation_run(db)
        imported = e2e._import_corpus(db, store, emb)
    finally:
        db.close()
    print(
        json.dumps(
            {
                "correlation_run_id": crun,
                "db": str(e2e._DB_PATH),
                "collection": e2e.SMOKE_COLLECTION,
                "vectors": store.count(),
                "docs": len(imported),
            },
            ensure_ascii=False,
        )
    )


def cmd_serve() -> None:
    from aiops_platform.tasks.celery_app import celery_app

    celery_app.conf.task_always_eager = True
    celery_app.conf.task_eager_propagates = True
    import uvicorn

    uvicorn.run(
        "aiops_platform.main:create_app",
        factory=True,
        host="127.0.0.1",
        port=8010,
        log_level="warning",
    )


def cmd_cleanup() -> None:
    from aiops_platform.modules.knowledge.collection import get_qdrant_client

    qdrant = get_qdrant_client()
    try:
        qdrant.delete_collection(COLLECTION)
        print(f"deleted collection {COLLECTION}")
    except Exception as e:
        print(f"collection cleanup skipped: {e}")
    if DB_PATH.exists():
        try:
            DB_PATH.unlink()
            print(f"deleted db {DB_PATH}")
        except Exception as e:
            print(f"db cleanup skipped: {e}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("cmd", choices=["seed", "serve", "cleanup"])
    args = p.parse_args()
    if args.cmd == "seed":
        cmd_seed()
    elif args.cmd == "serve":
        cmd_serve()
    else:
        cmd_cleanup()
