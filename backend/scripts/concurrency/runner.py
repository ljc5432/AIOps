"""Bounded open-arrival HTTP workloads and separately observed task completion."""
import argparse
import asyncio
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import time
import uuid
from collections import Counter
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from .generate import sha256

TERMINAL = {"SUCCEEDED", "PARTIAL_SUCCEEDED", "FAILED", "CANCELED", "TIMED_OUT"}
KINDS = {"sample_submit", "duplicate_submit", "task_list", "task_get", "upload", "detection_submit"}


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def distribution(values):
    ordered = sorted(values)
    if not ordered:
        return {"n": 0, "p50": None, "p95": None, "p99": None, "max": None}
    def percentile(q):
        position = (len(ordered) - 1) * q
        lo, hi = math.floor(position), math.ceil(position)
        return round(ordered[lo] + (ordered[hi] - ordered[lo]) * (position - lo), 3)
    return {"n": len(ordered), "p50": percentile(.5), "p95": percentile(.95),
            "p99": percentile(.99), "max": round(ordered[-1], 3)}


def elapsed_ms(snapshot, start, end):
    if not snapshot.get(start) or not snapshot.get(end):
        return None
    try:
        a = datetime.fromisoformat(snapshot[start].replace("Z", "+00:00"))
        b = datetime.fromisoformat(snapshot[end].replace("Z", "+00:00"))
        delta = (b - a).total_seconds() * 1000
        return delta if math.isfinite(delta) and delta >= 0 else None
    except (ValueError, TypeError):
        return None


def validate_workload(config):
    required = {"version", "name", "duration_s", "rate_per_s", "max_in_flight",
                "request_timeout_s", "drain_timeout_s", "poll_interval_s", "seed", "operations"}
    if (not required <= config.keys() or config.keys() - required - {"max_start_lag_ms"}
            or config["version"] != 1):
        raise ValueError("invalid workload schema/version")
    if not isinstance(config["seed"], int) or not isinstance(config["name"], str):
        raise ValueError("seed/name has invalid type")
    for key in ("duration_s", "rate_per_s", "request_timeout_s", "drain_timeout_s", "poll_interval_s"):
        value = config[key]
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
            raise ValueError(f"{key} must be finite and positive")
    if config["duration_s"] > 600 or math.ceil(config["duration_s"] * config["rate_per_s"]) > 30000:
        raise ValueError("workload exceeds local benchmark limit (600 s / 30000 arrivals)")
    if not isinstance(config["max_in_flight"], int) or not 1 <= config["max_in_flight"] <= 256:
        raise ValueError("max_in_flight must be 1..256")
    if not config["operations"]:
        raise ValueError("operations cannot be empty")
    lag = config.get("max_start_lag_ms", 1000)
    if not isinstance(lag, (int, float)) or not math.isfinite(lag) or lag <= 0:
        raise ValueError("max_start_lag_ms must be finite and positive")
    for op in config["operations"]:
        if op.keys() - {"kind", "weight", "file", "limit"}:
            raise ValueError("unknown operation fields")
        if op.get("kind") not in KINDS or not isinstance(op.get("weight"), int) or op["weight"] <= 0:
            raise ValueError("invalid operation or weight")
        if op["kind"] == "upload" and Path(op.get("file", "")).name != op.get("file"):
            raise ValueError("upload file must be a plain generated filename")
        if "limit" in op and (not isinstance(op["limit"], int) or not 1 <= op["limit"] <= 200):
            raise ValueError("list limit must be 1..200")


def classify(status, creates_task):
    if status == 429:
        return "throttled"
    if status >= 500:
        return "server_error"
    if status >= 400:
        return "client_error"
    if creates_task:
        return "accepted" if status == 202 else "protocol_error"
    return "ok" if status == 200 else "protocol_error"


def validate_target(base_url):
    parsed = urlsplit(base_url)
    if (parsed.scheme not in {"http", "https"} or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}
            or parsed.username or parsed.password or parsed.path not in {"", "/"}
            or parsed.query or parsed.fragment):
        raise ValueError("target must be a loopback origin without credentials, path or query")


async def preflight(client, config, allow_smoke):
    response = await client.get("/__bench__/info")
    response.raise_for_status()
    info = response.json()
    if info.get("benchmark_protocol") != "aiops-concurrency-v1":
        raise ValueError("target is not the dedicated benchmark entry point")
    if info.get("mode") == "sqlite-eager-smoke":
        if not allow_smoke or config["max_in_flight"] != 1:
            raise ValueError("SQLite smoke requires --allow-smoke and max_in_flight=1")
    elif info.get("mode") != "mysql-redis-celery" or info.get("celery_eager") is not False:
        raise ValueError("unexpected benchmark runtime")
    # Never copy arbitrary server response fields into a report.
    keys = ("mode", "db_pool_size", "db_max_overflow", "celery_eager", "sample_service_seconds",
            "worker_concurrency_declared", "worker_pool_declared", "server_os", "resource_profile", "schema_setup",
            "external_llm", "ingress", "queue_profile", "task_backlog_global", "task_backlog_per_user",
            "task_backlog_per_type", "task_lease_seconds", "task_heartbeat_seconds")
    return {key: info.get(key) for key in keys}


def load_files(config, data_dir, prepare_file):
    names = {op["file"] for op in config["operations"] if op["kind"] == "upload"}
    if prepare_file:
        names.add(prepare_file)
    if not names:
        return {}, {}
    if data_dir is None:
        raise ValueError("--data-dir is required for ingestion/detection workloads")
    manifest = json.loads((data_dir / "manifest.json").read_text(encoding="utf-8"))
    entries = {entry["file"]: entry for entry in manifest["datasets"].values()}
    blobs, metadata = {}, {}
    for name in sorted(names):
        if Path(name).name != name or name not in entries:
            raise ValueError("file must be listed in the generated manifest")
        path = data_dir / name
        if path.stat().st_size > 64 * 1024 * 1024 or sha256(path) != entries[name]["sha256"]:
            raise ValueError("generated file checksum/size check failed")
        blobs[name] = path.read_bytes()
        metadata[name] = {key: entries[name][key] for key in ("sha256", "rows", "bytes")}
    return blobs, metadata


async def prepare_dataset(client, name, content, run_id, timeout_s):
    started = time.perf_counter()
    response = await client.post("/api/datasets/upload",
                                data={"dataset_name": f"bench-{run_id}-prepare"},
                                files={"file": (name, content, "text/csv")})
    if response.status_code != 202:
        raise ValueError(f"setup upload failed: HTTP {response.status_code}")
    body = response.json()
    task_id = body["task"]["task_id"]
    deadline = time.perf_counter() + timeout_s
    while time.perf_counter() < deadline:
        detail = await client.get(f"/api/tasks/{task_id}")
        detail.raise_for_status()
        task = detail.json()
        if task["status"] in TERMINAL:
            if task["status"] != "SUCCEEDED" or task.get("business_result_code") != "INGESTION_COMPLETE":
                raise ValueError("setup ingestion failed or processed only partial data")
            return body["dataset"]["dataset_version_id"], {
                "ingested_rows": task.get("output_refs", {}).get("metrics"),
                "client_observed_ms": (time.perf_counter() - started) * 1000,
                "queue_wait_ms": elapsed_ms(task, "queued_at", "started_at"),
                "execution_ms": elapsed_ms(task, "started_at", "finished_at"),
            }
        await asyncio.sleep(.5)
    raise ValueError("setup ingestion did not finish within setup timeout")


async def run_workload(client, config, blobs=None, dataset_id=None):
    """One arrival loop; no hidden producer queue. Completion polls are accounted separately."""
    validate_workload(config)
    blobs = blobs or {}
    rng, run_id = random.Random(config["seed"]), uuid.uuid4().hex[:12]
    operations = config["operations"]
    planned = math.ceil(config["duration_s"] * config["rate_per_s"])
    choices = rng.choices(operations, weights=[op["weight"] for op in operations], k=planned)
    rows, tasks, skipped, active, backlog, errors = [], {}, [], set(), [], []
    start = time.perf_counter()
    stop_polling = asyncio.Event()
    poll_limit = asyncio.Semaphore(min(8, config["max_in_flight"]))

    def observe(body, sent_at=None):
        if not isinstance(body, dict) or not isinstance(body.get("task_id"), str):
            return None
        task_id = body["task_id"]
        item = tasks.setdefault(task_id, {"task_id": task_id, "sent_at_s": sent_at})
        if item["sent_at_s"] is None and sent_at is not None:
            item["sent_at_s"] = sent_at
        for key in ("status", "task_type", "created_at", "queued_at", "started_at", "finished_at", "attempt_count"):
            if key in body:
                item[key] = body[key]
        if item.get("status") in TERMINAL:
            item.setdefault("observed_terminal_at_s", time.perf_counter() - start)
        return task_id

    async def request(kind, method, path, creates=False, **kwargs):
        before = time.perf_counter()
        row = {"kind": kind, "sent_at_s": before - start, "status_code": None}
        body = None
        cancelled = False
        try:
            response = await client.request(method, path, **kwargs)
            row["status_code"] = response.status_code
            row["outcome"] = classify(response.status_code, creates)
            if response.status_code == 429:
                try:
                    row["retry_after_seconds"] = max(0, int(response.headers.get("Retry-After", "0")))
                except ValueError:
                    row["retry_after_seconds"] = 0
            if response.status_code in {200, 202}:
                try:
                    body = response.json()
                except ValueError:
                    row["outcome"] = "protocol_error"
            if creates and row["outcome"] == "accepted":
                task = body.get("task", body) if isinstance(body, dict) else None
                task_id = observe(task, row["sent_at_s"])
                if not task_id:
                    row["outcome"] = "protocol_error"
                else:
                    row["task_id"] = task_id
            elif kind in {"poll", "task_get"} and row["outcome"] == "ok":
                observe(body)
        except httpx.TimeoutException:
            row["outcome"] = "timeout"
        except httpx.RequestError:
            row["outcome"] = "transport_error"
        except asyncio.CancelledError:
            row["outcome"] = "observation_cancelled"
            cancelled = True
        row["latency_ms"] = (time.perf_counter() - before) * 1000
        row["finished_at_s"] = time.perf_counter() - start
        rows.append(row)
        if cancelled:
            raise asyncio.CancelledError
        return row

    async def poll_one(task_id):
        async with poll_limit:
            await request("poll", "GET", f"/api/tasks/{task_id}")

    async def poll():
        while not stop_polling.is_set():
            pending = [key for key, task in tasks.items() if task.get("status") not in TERMINAL]
            # At most eight outstanding poll requests, including their local waiting list.
            for index in range(0, len(pending), min(8, config["max_in_flight"])):
                if stop_polling.is_set():
                    break
                await asyncio.gather(*(poll_one(key) for key in pending[index:index + min(8, config["max_in_flight"]) ]))
            counts = Counter(task.get("status", "UNKNOWN") for task in tasks.values())
            backlog.append({"at_s": time.perf_counter() - start, "known_task_states": dict(counts)})
            try:
                await asyncio.wait_for(stop_polling.wait(), timeout=config["poll_interval_s"])
            except TimeoutError:
                pass

    async def execute(op, index, lag_ms):
        kind = op["kind"]
        if kind in {"sample_submit", "duplicate_submit"}:
            logical = "repeated-request" if kind == "duplicate_submit" else index
            row = await request(kind, "POST", "/api/tasks", True,
                          json={"task_type": "SAMPLE", "input": {"benchmark_run": run_id, "logical_request": logical}},
                          headers={"Idempotency-Key": f"bench-{run_id}-{logical}"})
        elif kind == "upload":
            row = await request(kind, "POST", "/api/datasets/upload", True,
                          data={"dataset_name": f"bench-{run_id}-{index}"},
                          files={"file": (op["file"], blobs[op["file"]], "text/csv")})
        elif kind == "detection_submit":
            row = await request(kind, "POST", "/api/detection/runs", True,
                          json={"dataset_version_id": dataset_id, "detector_key": "statistical_zscore", "config": {}})
        elif kind == "task_get":
            if not tasks:
                skipped.append({"index": index, "kind": kind, "reason": "no_known_task", "schedule_lag_ms": lag_ms})
                return
            # Selection uses the arrival index, so poll timing cannot change random draw order.
            key = list(tasks)[index % len(tasks)]
            row = await request(kind, "GET", f"/api/tasks/{key}")
        else:
            row = await request(kind, "GET", "/api/tasks", params={"limit": op.get("limit", 20)})
        row["schedule_lag_ms"] = lag_ms

    def completed_request(future):
        active.discard(future)
        if not future.cancelled() and future.exception() is not None:
            errors.append(future.exception())

    observer = asyncio.create_task(poll())
    for index, op in enumerate(choices):
        due = start + index / config["rate_per_s"]
        await asyncio.sleep(max(0, due - time.perf_counter()))
        lag = (time.perf_counter() - due) * 1000
        if len(active) >= config["max_in_flight"] or lag > config.get("max_start_lag_ms", 1000):
            skipped.append({"index": index, "kind": op["kind"], "reason": "in_flight_limit" if
                            len(active) >= config["max_in_flight"] else "scheduler_late", "schedule_lag_ms": lag})
            continue
        future = asyncio.create_task(execute(op, index, lag))
        active.add(future)
        future.add_done_callback(completed_request)
    await asyncio.sleep(max(0, start + config["duration_s"] - time.perf_counter()))
    if active:
        await asyncio.gather(*list(active), return_exceptions=True)
    load_finished_s = time.perf_counter() - start
    deadline = time.perf_counter() + config["drain_timeout_s"]
    while any(task.get("status") not in TERMINAL for task in tasks.values()) and time.perf_counter() < deadline:
        await asyncio.sleep(min(.1, max(0, deadline - time.perf_counter())))
    stop_polling.set()
    # Stop read-only observation exactly at the cutoff; primary writes have all returned.
    observer.cancel()
    with suppress(asyncio.CancelledError):
        await observer
    if errors:
        raise errors[0]
    elapsed_s = time.perf_counter() - start
    primary = [row for row in rows if row["kind"] != "poll"]
    accepted = [row for row in primary if row["outcome"] == "accepted"]
    completed = [task for task in tasks.values() if task.get("status") in TERMINAL]
    succeeded = [task for task in completed if task["status"] == "SUCCEEDED"]
    creates = {"sample_submit", "duplicate_submit", "upload", "detection_submit"}
    uncertain = [row for row in primary if row["kind"] in creates and row["outcome"] in {
        "timeout", "transport_error", "server_error", "protocol_error"}]
    summary = {
        "planned_arrivals": planned, "sent_primary": len(primary), "client_skipped": len(skipped),
        "skip_reasons": dict(Counter(item["reason"] for item in skipped)),
        "primary_outcomes": dict(Counter(row["outcome"] for row in primary)),
        "http_status_counts": dict(Counter(str(row["status_code"]) for row in primary)),
        "accepted_responses": len(accepted), "unique_accepted_tasks": len(tasks),
        "uncertain_submission_outcomes": len(uncertain),
        "throttled_with_retry_after": sum(row.get("retry_after_seconds", 0) > 0 for row in primary if row["status_code"] == 429),
        "terminal_observed": len(completed), "succeeded_observed": len(succeeded),
        "outstanding_at_cutoff": len(tasks) - len(completed),
        "observed_task_states": dict(Counter(task.get("status", "UNKNOWN") for task in tasks.values())),
        "load_wall_s": load_finished_s, "total_wall_s": elapsed_s,
        "configured_arrival_rate_per_s": config["rate_per_s"],
        "accepted_responses_per_load_s": len(accepted) / load_finished_s,
        "succeeded_tasks_per_total_s": len(succeeded) / elapsed_s,
        "succeeded_observed_during_arrivals": sum(task["observed_terminal_at_s"] <= config["duration_s"] for task in succeeded),
        "primary_latency_ms": distribution([row["latency_ms"] for row in primary]),
        "scheduler_lag_ms": distribution([row["schedule_lag_ms"] for row in primary] + [row["schedule_lag_ms"] for row in skipped]),
        "poll_requests": len(rows) - len(primary),
        "poll_outcomes": dict(Counter(row["outcome"] for row in rows if row["kind"] == "poll")),
        "by_operation": {}, "task_timings_ms": {}, "by_task_type": {},
    }
    for kind in sorted({row["kind"] for row in primary}):
        group = [row for row in primary if row["kind"] == kind]
        summary["by_operation"][kind] = {"count": len(group),
            "outcomes": dict(Counter(row["outcome"] for row in group)),
            "latency_ms": distribution([row["latency_ms"] for row in group])}
    for label, a, b in (("queue_wait", "queued_at", "started_at"),
                         ("execution", "started_at", "finished_at"),
                         ("server_end_to_end", "created_at", "finished_at")):
        values = [elapsed_ms(task, a, b) for task in tasks.values()]
        summary["task_timings_ms"][label] = distribution([value for value in values if value is not None])
    summary["task_timings_ms"]["client_observed_end_to_end"] = distribution([
        (task["observed_terminal_at_s"] - task["sent_at_s"]) * 1000 for task in completed
        if task["sent_at_s"] is not None])
    for kind in sorted({task.get("task_type", "UNKNOWN") for task in tasks.values()}):
        group = [task for task in tasks.values() if task.get("task_type", "UNKNOWN") == kind]
        timings = {}
        for label, a, b in (("queue_wait", "queued_at", "started_at"),
                             ("execution", "started_at", "finished_at")):
            values = [elapsed_ms(task, a, b) for task in group]
            timings[label] = distribution([value for value in values if value is not None])
        summary["by_task_type"][kind] = {"count": len(group),
            "states": dict(Counter(task.get("status", "UNKNOWN") for task in group)), **timings}
    duplicates = [row for row in accepted if row["kind"] == "duplicate_submit"]
    unique_duplicates = len({row["task_id"] for row in duplicates})
    summary["idempotency"] = {"accepted_responses": len(duplicates), "distinct_task_ids": unique_duplicates,
                               "extra_tasks": max(0, unique_duplicates - 1),
                               "verdict": "missing" if unique_duplicates > 1 else
                               "single_task_observed" if len(duplicates) > 1 else "insufficient_samples"}
    return {"run_id": run_id, "summary": summary, "requests": rows,
            "skipped_arrivals": skipped, "tasks": list(tasks.values()), "state_samples": backlog}


def code_state():
    root = Path(__file__).resolve().parents[3]
    def git(*args):
        return subprocess.check_output(["git", "-C", str(root), *args], stderr=subprocess.DEVNULL, text=True).strip()
    try:
        revision, dirty = git("rev-parse", "HEAD"), bool(git("status", "--porcelain"))
    except (OSError, subprocess.SubprocessError):
        revision, dirty = "unavailable", None
    digest = hashlib.sha256()
    for path in sorted((root / "backend/aiops_platform").rglob("*.py")):
        digest.update(path.relative_to(root).as_posix().encode())
        digest.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return {"git_revision": revision, "git_dirty": dirty, "runner_sha256": sha256(Path(__file__)),
            "application_sha256": digest.hexdigest()}


def markdown_report(result):
    summary = result["summary"]
    lines = ["# AIOps concurrency run", "", f"Runtime: `{result['runtime']['mode']}`. "
             "Synthetic data; direct API; no external model calls.", "",
             "| Measure | Value |", "| --- | ---: |"]
    for key in ("planned_arrivals", "sent_primary", "client_skipped", "accepted_responses", "unique_accepted_tasks",
                "terminal_observed", "succeeded_observed", "outstanding_at_cutoff", "uncertain_submission_outcomes",
                "accepted_responses_per_load_s", "succeeded_tasks_per_total_s"):
        value = summary[key]
        lines.append(f"| {key} | {round(value, 3) if isinstance(value, float) else value} |")
    lines += ["", "| Latency (ms) | n | p50 | p95 | p99 |", "| --- | ---: | ---: | ---: | ---: |"]
    for name, stats in {"HTTP primary": summary["primary_latency_ms"], **summary["task_timings_ms"]}.items():
        lines.append(f"| {name} | {stats['n']} | {stats['p50']} | {stats['p95']} | {stats['p99']} |")
    lines += ["", f"Idempotency observation: `{summary['idempotency']['verdict']}`.", "",
              "429 responses are throttling, not accepted tasks. Poll traffic is separate. "
              "Outstanding tasks and uncertain writes are not counted as success. "
              "Task state samples concern this run only and are not global queue depth. "
              "SQLite eager smoke is not a distributed capacity measurement.", ""]
    return "\n".join(lines)


async def execute_cli(args):
    validate_target(args.base_url)
    config = json.loads(args.workload.read_text(encoding="utf-8"))
    validate_workload(config)
    code_at_start = code_state()
    # Claim the result path before sending writes, so a typo cannot destroy an older baseline.
    args.output.mkdir(parents=True, exist_ok=False)
    blobs, files = load_files(config, args.data_dir, args.prepare_file)
    limits = httpx.Limits(max_connections=config["max_in_flight"] + 8,
                         max_keepalive_connections=config["max_in_flight"] + 8)
    async with httpx.AsyncClient(base_url=args.base_url, timeout=config["request_timeout_s"],
                                limits=limits, trust_env=False, follow_redirects=False) as client:
        runtime = await preflight(client, config, args.allow_smoke)
        info = (await client.get("/__bench__/info")).json()
        if info.get("application_sha256") is not None and info["application_sha256"] != code_at_start["application_sha256"]:
            raise ValueError("running application differs from the source being measured; rebuild/restart it")
        initial_state = {}
        for key, path in (("tasks", "/api/tasks"), ("datasets", "/api/datasets")):
            response = await client.get(path, params={"limit": 1})
            response.raise_for_status()
            initial_state[key] = response.json()["total"]
        dataset_id = None
        setup = None
        if any(op["kind"] == "detection_submit" for op in config["operations"]):
            if not args.prepare_file:
                raise ValueError("detection requires --prepare-file (setup is excluded from measurements)")
        if args.prepare_file:
            dataset_id, setup = await prepare_dataset(client, args.prepare_file, blobs[args.prepare_file],
                                                      uuid.uuid4().hex[:12], args.setup_timeout)
            if setup["ingested_rows"] != files[args.prepare_file]["rows"]:
                raise ValueError("setup ingestion row count differs from generated manifest")
        result = await run_workload(client, config, blobs, dataset_id)
    result.update({"schema_version": 1, "recorded_at_utc": datetime.now(timezone.utc).isoformat(),
                   "workload": config, "workload_sha256": canonical_hash(config),
                   "data_files": files, "runtime": runtime, "initial_state": initial_state,
                   "setup_excluded_from_workload": setup,
                   "code": code_at_start, "code_changed_during_run": code_at_start != code_state(),
                   "client": {"python": platform.python_version(), "os": platform.system(),
                              "machine": platform.machine(), "cpu_count": os.cpu_count(), "httpx": httpx.__version__}})
    (args.output / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (args.output / "report.md").write_text(markdown_report(result), encoding="utf-8")
    print(json.dumps(result["summary"], indent=2))
    if args.require_idempotency and result["summary"]["idempotency"]["verdict"] != "single_task_observed":
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:18080")
    parser.add_argument("--workload", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--data-dir", type=Path)
    parser.add_argument("--prepare-file")
    parser.add_argument("--setup-timeout", type=float, default=180)
    parser.add_argument("--allow-smoke", action="store_true")
    parser.add_argument("--require-idempotency", action="store_true")
    args = parser.parse_args()
    try:
        raise SystemExit(asyncio.run(execute_cli(args)))
    except (ValueError, OSError, httpx.HTTPError) as exc:
        # Avoid printing response bodies, connection URLs, credentials or local paths.
        parser.exit(1, f"benchmark aborted ({type(exc).__name__}); check configuration and isolated services\n")


if __name__ == "__main__":
    main()
