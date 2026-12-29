"""Launch an isolated SQLite/eager child server and exercise the HTTP tooling.

This is a functional smoke test, never a distributed capacity measurement.
No shell, user configuration, user database or paid external service is used.
"""
import argparse
import asyncio
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import httpx

from .runner import execute_cli


def main():
    root = Path(__file__).resolve().parents[3]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--workload", type=Path, default=root / "benchmarks/workloads/smoke.json")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--prepare-file")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    # Only basic process-launch variables survive; project credentials do not.
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG"}}
    env.update({"PYTHONUTF8": "1", "APP_ENV": "bench", "BENCH_SQLITE_SMOKE": "1", "AUTH_ENABLED": "false",
                "DATABASE_URL": "sqlite:///" + (output / "smoke.sqlite").as_posix(),
                "CELERY_BROKER_URL": "memory://", "CELERY_RESULT_BACKEND": "cache+memory://",
                "DATA_DIR": str(output / "uploads"), "EMBEDDING_PROVIDER": "fake",
                "LLM_API_KEY": "", "QDRANT_API_KEY": "", "ADMIN_INITIAL_PASSWORD": "bench-smoke-only",
                "JWT_SECRET_KEY": "bench-smoke-only", "LOG_FORMAT": "json"})
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    with (output / "server.log").open("w", encoding="utf-8") as log:
        process = subprocess.Popen([sys.executable, "-m", "uvicorn", "scripts.concurrency.bench_app:app",
                                    "--host", "127.0.0.1", "--port", str(port)],
                                   cwd=root / "backend", env=env, stdout=log, stderr=log,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        try:
            deadline = time.perf_counter() + 30
            with httpx.Client(base_url=base_url, timeout=1, trust_env=False) as client:
                while time.perf_counter() < deadline:
                    if process.poll() is not None:
                        raise RuntimeError("isolated smoke server exited; inspect the local server.log")
                    try:
                        if client.get("/__bench__/info").status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError("isolated smoke server readiness timed out")
            run_args = argparse.Namespace(base_url=base_url, workload=args.workload,
                output=output / "measurement", data_dir=args.data_dir, prepare_file=args.prepare_file,
                setup_timeout=60, allow_smoke=True, require_idempotency=False)
            code = asyncio.run(execute_cli(run_args))
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
