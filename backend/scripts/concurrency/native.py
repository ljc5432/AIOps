"""Exercise isolated Docker MySQL/Redis with the current Python environment.

Run the native compose overlay's mysql/redis first. This starts and stops only
its own API/threads-worker child processes. Results are not Linux-prefork capacity.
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
    parser.add_argument("--workload", type=Path, default=root / "benchmarks/workloads/duplicates.json")
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--prepare-file")
    parser.add_argument("--project-name", default="aiops-concurrency-bench")
    parser.add_argument("--verify-fixes", action="store_true")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    env = {key: value for key, value in os.environ.items()
           if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LANG"}}
    env.update({"PYTHONUTF8": "1", "APP_ENV": "bench", "AUTH_ENABLED": "false",
                "DATABASE_URL": "mysql+pymysql://bench:bench-only@127.0.0.1:13306/aiops_bench?charset=utf8mb4",
                "CELERY_BROKER_URL": "redis://127.0.0.1:16379/1",
                "CELERY_RESULT_BACKEND": "redis://127.0.0.1:16379/2",
                "DATA_DIR": str(output / "uploads"), "EMBEDDING_PROVIDER": "fake",
                "LLM_API_KEY": "", "QDRANT_API_KEY": "", "ADMIN_INITIAL_PASSWORD": "bench-native-only",
                "JWT_SECRET_KEY": "bench-native-only", "LOG_FORMAT": "json",
                "BENCH_WORKER_CONCURRENCY": "2", "BENCH_WORKER_POOL": "threads", "BENCH_NATIVE_THREADS": "1",
                "BENCH_RESOURCE_PROFILE": "native-app-no-container-quota-infra-compose-limits",
                "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    # Fail before spawning processes unless these ports belong to our isolated compose project.
    command = ["docker", "compose", "--project-name", args.project_name, "-f", str(root / "deploy/compose.bench.yml"),
               "-f", str(root / "deploy/compose.bench.native.yml")]
    for service in ("mysql", "redis"):
        port = "3306" if service == "mysql" else "6379"
        expected = "127.0.0.1:13306" if service == "mysql" else "127.0.0.1:16379"
        actual = subprocess.check_output([*command, "port", service, port], stderr=subprocess.DEVNULL, text=True).strip()
        if actual != expected:
            raise RuntimeError("isolated benchmark infrastructure not found at expected loopback ports")
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    base_url = f"http://127.0.0.1:{port}"
    processes = []
    with (output / "server.log").open("w", encoding="utf-8") as api_log, (output / "worker.log").open("w", encoding="utf-8") as worker_log, (output / "maintenance.log").open("w", encoding="utf-8") as maintenance_log:
        def spawn(arguments, log):
            process = subprocess.Popen([sys.executable, "-m", *arguments], cwd=root / "backend", env=env,
                stdout=log, stderr=log, creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            processes.append(process)
            return process
        try:
            api = spawn(["uvicorn", "scripts.concurrency.bench_app:app", "--host", "127.0.0.1", "--port", str(port)], api_log)
            deadline = time.perf_counter() + 40
            with httpx.Client(base_url=base_url, timeout=1, trust_env=False) as client:
                while time.perf_counter() < deadline:
                    if api.poll() is not None:
                        raise RuntimeError("isolated API exited; inspect the local server.log")
                    try:
                        if client.get("/__bench__/info").status_code == 200:
                            break
                    except httpx.HTTPError:
                        pass
                    time.sleep(.1)
                else:
                    raise RuntimeError("isolated API readiness timed out")
            if args.verify_fixes:
                with (output / "fix-probes.log").open("w", encoding="utf-8") as probe_log:
                    subprocess.run([sys.executable, "-m", "scripts.concurrency.verify_fixes", "--output",
                                    str(output / "fix-probes.json")], cwd=root / "backend", env=env,
                                   stdout=probe_log, stderr=probe_log, timeout=90, check=True,
                                   creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
            worker = spawn(["scripts.concurrency.native_worker"], worker_log)
            spawn(["aiops_platform.tasks.maintenance", "--interval", "0.5"], maintenance_log)
            # Wait for the actual worker's broker connection/ready marker.
            import redis
            broker = redis.Redis(host="127.0.0.1", port=16379, db=1, socket_timeout=2)
            # Redis readiness alone does not prove worker readiness; inspect worker log marker.
            deadline = time.perf_counter() + 30
            while time.perf_counter() < deadline:
                if worker.poll() is not None:
                    raise RuntimeError("isolated worker exited; inspect the local worker.log")
                broker.ping()
                if " ready." in (output / "worker.log").read_text(encoding="utf-8", errors="replace"):
                    break
                time.sleep(.1)
            else:
                raise RuntimeError("isolated worker readiness timed out")
            run_args = argparse.Namespace(base_url=base_url, workload=args.workload,
                output=output / "measurement", data_dir=args.data_dir, prepare_file=args.prepare_file,
                setup_timeout=180, allow_smoke=False, require_idempotency=False)
            code = asyncio.run(execute_cli(run_args))
        finally:
            for process in reversed(processes):
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
    raise SystemExit(code)


if __name__ == "__main__":
    main()
