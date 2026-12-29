"""Reproducible acceptance and scoped fault injection for compose.bench.yml only."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import re
import subprocess
from threading import Event, Thread
import time
from uuid import uuid4

import httpx

from .runner import code_state, distribution, execute_cli, validate_target

ROOT = Path(__file__).resolve().parents[3]
TERMINAL = {"SUCCEEDED", "PARTIAL_SUCCEEDED", "FAILED", "TIMED_OUT", "CANCELED"}


class Stack:
    def __init__(self, project):
        if not re.fullmatch(r"aiops-concurrency-[a-z0-9-]+", project):
            raise ValueError("Fault injection requires a dedicated aiops-concurrency-* project")
        self.project = project
        self.command = ["docker", "compose", "-p", project, "-f", str(ROOT / "deploy/compose.bench.yml")]
        self.containers = {}
        ids = self.run("ps", "-q").split()
        for container_id in ids:
            label_format = '{{index .Config.Labels "com.docker.compose.project"}}|{{index .Config.Labels "com.docker.compose.service"}}'
            owner, service = subprocess.check_output(["docker", "inspect", "--format", label_format, container_id], text=True).strip().split("|")
            if owner != project:
                raise ValueError("Container ownership mismatch")
            self.containers[service] = container_id
        if not {"backend", "mysql", "redis", "worker", "worker-control", "worker-ingestion", "maintenance", "task-metrics"} <= self.containers.keys():
            raise ValueError("Dedicated reliability stack is incomplete")

    def run(self, *args, input=None, timeout=60):
        completed = subprocess.run([*self.command, *args], input=input, capture_output=True, text=True,
                                   encoding="utf-8", timeout=timeout)
        if completed.returncode:
            raise RuntimeError("Scoped benchmark compose command failed; inspect the isolated stack")
        return completed.stdout

    def snapshot(self):
        result = {}
        for service, container_id in self.containers.items():
            fields = subprocess.check_output(["docker", "inspect", "--format",
                "{{.Image}} {{.HostConfig.NanoCpus}} {{.HostConfig.Memory}} {{.State.OOMKilled}} {{.RestartCount}}", container_id], text=True).split()
            result[service] = {"image_id": fields[0], "cpu_limit": int(fields[1]) / 1e9,
                               "memory_limit_bytes": int(fields[2]), "oom_killed": fields[3] == "true", "restart_count": int(fields[4])}
        return result

    def mysql_status(self):
        output = self.run("exec", "-T", "mysql", "sh", "-c",
                          'MYSQL_PWD="$MYSQL_PASSWORD" mysql -h 127.0.0.1 -u bench aiops_bench -N -e '
                          '"SHOW GLOBAL STATUS WHERE Variable_name IN (\'Threads_connected\',\'Threads_running\',\'Max_used_connections\', '
                          '\'Innodb_buffer_pool_wait_free\',\'Innodb_buffer_pool_reads\',\'Innodb_buffer_pool_read_requests\');"')
        return {parts[0]: int(parts[1]) for line in output.splitlines() if len(parts := line.split()) == 2}

    def mysql_settings(self):
        output = self.run("exec", "-T", "mysql", "sh", "-c",
                          'MYSQL_PWD="$MYSQL_PASSWORD" mysql -h 127.0.0.1 -u bench aiops_bench -N -e '
                          '"SHOW GLOBAL VARIABLES WHERE Variable_name IN (\'innodb_buffer_pool_size\',\'innodb_io_capacity\', '
                          '\'innodb_flush_log_at_trx_commit\',\'sync_binlog\');"')
        return {parts[0]: int(parts[1]) for line in output.splitlines() if len(parts := line.split()) == 2}

    def worker_pools(self):
        output = self.run("exec", "-T", "backend", "python", "-c",
            "import json; from aiops_platform.tasks.celery_app import celery_app; "
            "stats=celery_app.control.inspect(timeout=5).stats() or {}; "
            "print(json.dumps({key.split('@')[0]:{'implementation':value['pool']['implementation'],"
            "'max_concurrency':value['pool']['max-concurrency'],'prefetch_count':value['prefetch_count']} "
            "for key,value in stats.items()}))")
        result = json.loads(output)
        assert {"compute", "control", "ingestion", "diagnosis"} <= result.keys()
        assert result["compute"]["max_concurrency"] == 2
        assert all("prefork" in item["implementation"] for item in result.values())
        return result


class Monitor:
    def __init__(self, stack):
        self.stack, self.stop = stack, Event()
        self.samples, self.errors = [], 0
        self.thread = Thread(target=self.collect, daemon=True)

    def collect(self):
        with httpx.Client(trust_env=False, timeout=5) as client:
            while not self.stop.is_set():
                try:
                    body = client.get("http://127.0.0.1:19101/metrics").text
                    values = {}
                    for line in body.splitlines():
                        if line and not line.startswith("#"):
                            key, value = line.rsplit(" ", 1)
                            values[key] = float(value)
                    output = subprocess.check_output(["docker", "stats", "--no-stream", "--format", "{{json .}}",
                                                       *self.stack.containers.values()], text=True, timeout=15)
                    stats = {}
                    reverse = {value[:12]: key for key, value in self.stack.containers.items()}
                    for line in output.splitlines():
                        item = json.loads(line)
                        service = reverse.get(item["ID"][:12])
                        if service:
                            stats[service] = {"cpu_percent": item["CPUPerc"], "memory": item["MemUsage"]}
                    self.samples.append({"at_monotonic_s": time.perf_counter(), "metrics": values, "resources": stats})
                except Exception:
                    self.errors += 1
                self.stop.wait(2)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *_):
        self.stop.set()
        self.thread.join(timeout=20)


def wait_task(client, task_id, timeout=120):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        response = client.get(f"/api/tasks/{task_id}")
        response.raise_for_status()
        task = response.json()
        if task["status"] in TERMINAL:
            return task
        time.sleep(.2)
    raise RuntimeError("Accepted synthetic task did not reach a terminal state")


def functional(stack, client, data_dir):
    source = (ROOT / "backend/scripts/concurrency/verify_reliability.py").read_text(encoding="utf-8")
    output = stack.run("exec", "-T", "backend", "python", "-c",
                       "import sys; __package__='scripts.concurrency'; exec(compile(sys.stdin.read(), '<reliability-probes>', 'exec'))",
                       input=source)
    result = json.loads(next(line.split("=", 1)[1] for line in output.splitlines() if line.startswith("RELIABILITY_RESULT=")))
    key = "acceptance-" + uuid4().hex
    body = {"task_type": "SAMPLE", "input": {"synthetic": True}}
    first = client.post("/api/tasks", json=body, headers={"Idempotency-Key": key})
    first.raise_for_status()
    changed = client.post("/api/tasks", json={**body, "input": {"synthetic": False}}, headers={"Idempotency-Key": key})
    assert changed.status_code == 409
    assert wait_task(client, first.json()["task_id"])["status"] == "SUCCEEDED"
    result["http_key_conflict_status"] = changed.status_code
    content = (data_dir / "metrics-smoke.csv").read_bytes()
    dataset_name = "same-name-" + uuid4().hex[:8]

    def upload(index):
        # Different bytes but same display name/file name. The blank line preserves CSV row semantics.
        payload = content + b"\n" * index
        response = client.post("/api/datasets/upload", data={"dataset_name": dataset_name},
                               files={"file": ("metrics.csv", payload, "text/csv")},
                               headers={"Idempotency-Key": key + f"-upload-{index}"})
        response.raise_for_status()
        return response.json()

    with ThreadPoolExecutor(max_workers=2) as pool:
        uploads = list(pool.map(upload, [1, 2]))
    assert uploads[0]["task"]["input_refs"]["file_path"] != uploads[1]["task"]["input_refs"]["file_path"]
    assert uploads[0]["dataset"]["content_hash"] != uploads[1]["dataset"]["content_hash"]
    assert all(wait_task(client, item["task"]["task_id"])["output_refs"]["metrics"] == 180 for item in uploads)
    repeated = upload(1)
    assert repeated["task"]["task_id"] == uploads[0]["task"]["task_id"]
    result["same_name_uploads"] = {"distinct_files": 2, "distinct_digests": 2, "rows_each": 180, "retry_reuses_task": True}
    result["passed"] = True
    return result


def workload(name, output, data_dir, *, prepare=False, idempotent=False):
    args = argparse.Namespace(base_url="http://127.0.0.1:18080", workload=ROOT / f"benchmarks/workloads/{name}.json",
                              output=output, data_dir=data_dir, prepare_file="metrics-medium.csv" if prepare else None,
                              setup_timeout=180, allow_smoke=False, require_idempotency=idempotent)
    stop, read_probe = Event(), {"statuses": [], "latencies_ms": [], "active_type_samples": [], "errors": 0}

    def probe():
        with httpx.Client(timeout=5, trust_env=False) as client:
            while not stop.is_set():
                try:
                    started = time.perf_counter()
                    response = client.get("http://127.0.0.1:18080/api/tasks", params={"limit": 20})
                    read_probe["statuses"].append(response.status_code)
                    read_probe["latencies_ms"].append((time.perf_counter() - started) * 1000)
                    body = client.get("http://127.0.0.1:19101/metrics").text
                    for line in body.splitlines():
                        if line.startswith('task_admission_active{scope="type:SAMPLE"}'):
                            read_probe["active_type_samples"].append(float(line.rsplit(" ", 1)[1]))
                except Exception:
                    read_probe["errors"] += 1
                stop.wait(.25)

    thread = Thread(target=probe, daemon=True) if "overload" in name else None
    if thread:
        thread.start()
    try:
        with redirect_stdout(io.StringIO()):
            code = asyncio.run(execute_cli(args))
    finally:
        stop.set()
        if thread:
            thread.join(timeout=10)
    result = json.loads((output / "result.json").read_text(encoding="utf-8"))
    summary = result["summary"]
    passed = (code == 0 and summary["client_skipped"] == summary["outstanding_at_cutoff"] ==
              summary["uncertain_submission_outcomes"] == 0 and
              summary["succeeded_observed"] == summary["unique_accepted_tasks"])
    if "overload" not in name:
        passed &= all(key in {"ok", "accepted"} for key in summary["primary_outcomes"])
        passed &= summary["primary_latency_ms"]["p95"] <= 300 and summary["primary_latency_ms"]["p99"] <= 800
    if "mixed" in name:
        queue_p95 = summary["task_timings_ms"]["queue_wait"]["p95"]
        e2e_p95 = summary["task_timings_ms"]["server_end_to_end"]["p95"]
        passed &= queue_p95 is not None and queue_p95 <= 5000
        passed &= e2e_p95 is not None and e2e_p95 <= 15000
    if "overload" in name:
        passed &= summary["http_status_counts"].get("429", 0) > 0
        passed &= summary["http_status_counts"].get("429", 0) == summary["throttled_with_retry_after"]
        passed &= all(key in {"accepted", "throttled"} for key in summary["primary_outcomes"])
        passed &= bool(read_probe["statuses"]) and set(read_probe["statuses"]) == {200} and read_probe["errors"] == 0
        passed &= bool(read_probe["active_type_samples"]) and max(read_probe["active_type_samples"]) <= 50
        passed &= read_probe["active_type_samples"][-1] == 0
    value = {"passed": bool(passed), "summary": summary, "code": result["code"], "runtime": result["runtime"]}
    if thread:
        value["read_probe"] = {"responses": len(read_probe["statuses"]), "status_counts":
            {str(status): read_probe["statuses"].count(status) for status in set(read_probe["statuses"])},
            "latency_ms": distribution(read_probe["latencies_ms"]), "errors": read_probe["errors"],
            "type_active_peak_sampled": max(read_probe["active_type_samples"], default=None),
            "type_active_final_sample": read_probe["active_type_samples"][-1] if read_probe["active_type_samples"] else None}
    return value


def wait_idle(timeout=180):
    deadline = time.perf_counter() + timeout
    while time.perf_counter() < deadline:
        body = httpx.get("http://127.0.0.1:19101/metrics", timeout=5, trust_env=False).text
        if 'task_db_exporter_up 1.0' in body and 'task_admission_active{scope="global"} 0.0' in body:
            return
        time.sleep(.5)
    raise RuntimeError("Previous accepted tasks have not drained; refusing an overlapping workload")


def faults(stack, client, data_dir):
    result = {}
    # Faults only target exact services whose compose ownership was verified by Stack.
    stack.run("stop", "-t", "2", "redis")
    ids, latencies = [], []
    try:
        for _ in range(8):
            started = time.perf_counter()
            response = client.post("/api/tasks", json={"task_type": "SAMPLE", "input": {"synthetic": True}},
                                   headers={"Idempotency-Key": "broker-outage-" + uuid4().hex})
            latencies.append((time.perf_counter() - started) * 1000)
            assert response.status_code == 202
            ids.append(response.json()["task_id"])
    finally:
        restored = time.perf_counter()
        stack.run("start", "redis")
    finished = [wait_task(client, task_id, 90) for task_id in ids]
    recovered_s = time.perf_counter() - restored
    assert all(task["status"] == "SUCCEEDED" for task in finished) and recovered_s <= 90
    result["broker_outage"] = {"accepted_while_offline": len(ids), "succeeded": len(finished),
                                "recovery_after_restart_s": recovered_s, "admission_latency_ms": distribution(latencies)}

    with (data_dir / "metrics-large.csv").open("rb") as source:
        response = client.post("/api/datasets/upload", data={"dataset_name": "worker-kill-" + uuid4().hex[:8]},
                               files={"file": ("metrics-large.csv", source, "text/csv")},
                               headers={"Idempotency-Key": "kill-" + uuid4().hex})
    response.raise_for_status()
    task_id, dataset_id = response.json()["task"]["task_id"], response.json()["dataset"]["dataset_version_id"]
    deadline = time.perf_counter() + 60
    while time.perf_counter() < deadline:
        current = client.get(f"/api/tasks/{task_id}").json()
        if current["status"] == "RUNNING":
            time.sleep(1)
            break
        if current["status"] in TERMINAL:
            raise RuntimeError("Import completed before worker kill; fault was not exercised")
        time.sleep(.05)
    else:
        raise RuntimeError("Ingestion worker never claimed the kill-probe task")
    assert client.get(f"/api/tasks/{task_id}").json()["status"] == "RUNNING"
    killed = time.perf_counter()
    stack.run("kill", "-s", "SIGKILL", "worker-ingestion")
    try:
        visible = client.get(f"/api/datasets/{dataset_id}/metrics", params={"limit": 1}).json()["total"]
        assert visible == 0
    finally:
        stack.run("start", "worker-ingestion")
    task = wait_task(client, task_id, 90)
    recovery_s = time.perf_counter() - killed
    total = client.get(f"/api/datasets/{dataset_id}/metrics", params={"limit": 1}).json()["total"]
    assert task["status"] == "SUCCEEDED" and task["attempt_count"] == 2 and total == 360000
    assert recovery_s <= 90
    result["worker_kill"] = {"visible_rows_after_kill": visible, "final_rows": total, "attempts": task["attempt_count"],
                             "kill_to_success_s": recovery_s, "succeeded": True}
    result["passed"] = True
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project-name", default="aiops-concurrency-v2")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path, required=True)
    parser.add_argument("--phase", choices=["functional", "loads", "faults", "all"], default="all")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    stack = Stack(args.project_name)
    results = {"contract": "benchmarks/ACCEPTANCE.md", "code": code_state(), "containers_before": stack.snapshot(),
               "results": {}, "database_before": stack.mysql_status(), "database_settings": stack.mysql_settings(),
               "worker_pools": stack.worker_pools()}
    with httpx.Client(base_url="http://127.0.0.1:18080", timeout=30, trust_env=False) as client, Monitor(stack) as monitor:
        info = client.get("/__bench__/info").json()
        assert info["benchmark_protocol"] == "aiops-concurrency-v1" and info["server_os"] == "Linux"
        assert info["application_sha256"] == results["code"]["application_sha256"]
        results["runtime"] = info

        def save(name, value):
            results["results"][name] = value
            (output / "acceptance.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"phase": name, "passed": value["passed"]}), flush=True)

        if args.phase in {"functional", "all"}:
            save("functional", functional(stack, client, args.data_dir))
        if args.phase in {"loads", "all"}:
            wait_idle()
            save("duplicates", workload("acceptance-duplicates", output / "duplicates", args.data_dir, idempotent=True))
            for index in range(1, 4):
                wait_idle()
                save(f"reads-{index}", workload("acceptance-reads", output / f"reads-{index}", args.data_dir))
            for index in range(1, 4):
                wait_idle()
                save(f"mixed-{index}", workload("acceptance-mixed", output / f"mixed-{index}", args.data_dir, prepare=True))
            wait_idle()
            save("overload", workload("acceptance-overload", output / "overload", args.data_dir))
        if args.phase in {"faults", "all"}:
            wait_idle()
            save("faults", faults(stack, client, args.data_dir))
    results.update(containers_after=stack.snapshot(), database_after=stack.mysql_status(),
                   monitoring={"errors": monitor.errors, "samples": monitor.samples})
    final = httpx.get("http://127.0.0.1:19101/metrics", trust_env=False).text
    results["final_task_metrics"] = [line for line in final.splitlines() if line and not line.startswith("#")]
    results["passed"] = all(value["passed"] for value in results["results"].values())
    results["code_changed"] = code_state() != results["code"]
    (output / "acceptance.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"acceptance_passed": results["passed"], "code_changed": results["code_changed"]}), flush=True)


if __name__ == "__main__":
    main()
