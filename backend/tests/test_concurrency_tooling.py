"""Verify statistics and load-driver behavior without claiming server capacity."""
import asyncio
import json

import httpx
import pytest

from scripts.concurrency.compare import compare
from scripts.concurrency.generate import generate
from scripts.concurrency.runner import (distribution, elapsed_ms, load_files, preflight,
                                        run_workload, validate_target)


def workload(kind="duplicate_submit", **overrides):
    return {"version": 1, "name": "test", "duration_s": .06, "rate_per_s": 50,
            "max_in_flight": 2, "request_timeout_s": 1, "drain_timeout_s": .1,
            "poll_interval_s": .01, "seed": 7,
            "operations": [{"kind": kind, "weight": 1}], **overrides}


def test_data_reproducibility_and_tamper_detection(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    first, second = generate(a, ["smoke", "small"]), generate(b, ["small", "smoke"])
    assert first["datasets"] == second["datasets"]
    assert first["datasets"]["small"]["rows"] == 3600
    config = workload("upload", operations=[{"kind": "upload", "weight": 1, "file": "metrics-smoke.csv"}])
    blobs, metadata = load_files(config, a, None)
    assert len(blobs["metrics-smoke.csv"]) == metadata["metrics-smoke.csv"]["bytes"]
    with (a / "metrics-smoke.csv").open("ab") as target:
        target.write(b"tampered")
    with pytest.raises(ValueError, match="checksum"):
        load_files(config, a, None)
    with pytest.raises(ValueError, match="empty"):
        generate(a, ["smoke"])


def test_percentiles_and_timestamp_gaps():
    assert distribution([])["p95"] is None
    assert distribution([10, 20])["p50"] == 15
    assert distribution([1, 2, 3, 4, 100])["p95"] == 80.8
    assert elapsed_ms({"a": "2026-01-01T00:00:01", "b": "2026-01-01T00:00:02"}, "a", "b") == 1000
    assert elapsed_ms({"a": "bad", "b": "bad"}, "a", "b") is None
    assert elapsed_ms({}, "a", "b") is None


def test_duplicate_detection_completion_and_poll_accounting():
    seen = []

    def handler(request):
        if request.method == "POST":
            seen.append((request.headers["Idempotency-Key"], json.loads(request.content)))
            return httpx.Response(202, json={"task_id": str(len(seen)), "status": "QUEUED", "task_type": "SAMPLE"})
        return httpx.Response(200, json={"task_id": request.url.path.rsplit("/", 1)[-1], "status": "SUCCEEDED",
            "task_type": "SAMPLE", "created_at": "2026-01-01T00:00:00Z", "queued_at": "2026-01-01T00:00:00Z",
            "started_at": "2026-01-01T00:00:01Z", "finished_at": "2026-01-01T00:00:02Z"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            return await run_workload(client, workload())
    result = asyncio.run(run())
    summary = result["summary"]
    assert len(seen) == 3 and len({key for key, body in seen}) == 1
    assert seen[0][1] == seen[1][1] == seen[2][1]
    assert summary["accepted_responses"] == summary["succeeded_observed"] == 3
    assert summary["idempotency"]["extra_tasks"] == 2
    assert summary["sent_primary"] == 3 and summary["poll_requests"] >= 3
    assert summary["task_timings_ms"]["queue_wait"]["p95"] == 1000


def test_429_timeout_and_unknown_write_are_not_success():
    codes = iter([429, 503, 202])
    def handler(request):
        return httpx.Response(next(codes), json={"error": "do not copy response bodies"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            return await run_workload(client, workload())
    result = asyncio.run(run())
    summary = result["summary"]
    assert summary["primary_outcomes"] == {"throttled": 1, "server_error": 1, "protocol_error": 1}
    assert summary["accepted_responses"] == summary["succeeded_observed"] == 0
    assert summary["uncertain_submission_outcomes"] == 2
    assert "do not copy" not in json.dumps(result)


def test_client_saturation_drops_arrivals_without_building_an_unbounded_queue():
    async def handler(request):
        await asyncio.sleep(.05)
        raise httpx.ReadTimeout("synthetic", request=request)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            return await run_workload(client, workload(duration_s=.02, rate_per_s=500, max_in_flight=1))
    summary = asyncio.run(run())["summary"]
    assert summary["planned_arrivals"] == 10
    assert summary["sent_primary"] == 1 and summary["client_skipped"] == 9
    assert summary["primary_outcomes"] == {"timeout": 1}
    assert summary["uncertain_submission_outcomes"] == 1


def test_unfinished_tasks_are_reported_at_cutoff():
    def handler(request):
        return httpx.Response(202 if request.method == "POST" else 200,
                              json={"task_id": "one", "status": "QUEUED"})
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            return await run_workload(client, workload(drain_timeout_s=.02))
    summary = asyncio.run(run())["summary"]
    assert summary["unique_accepted_tasks"] == summary["outstanding_at_cutoff"] == 1
    assert summary["terminal_observed"] == 0
    assert summary["task_timings_ms"]["execution"]["n"] == 0


def test_slow_poll_does_not_extend_the_observation_cutoff_or_invent_completion():
    async def handler(request):
        if request.method == "POST":
            return httpx.Response(202, json={"task_id": "one", "status": "QUEUED"})
        await asyncio.sleep(1)
        return httpx.Response(200, json={"task_id": "one", "status": "SUCCEEDED"})

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            return await run_workload(client, workload(drain_timeout_s=.02))
    summary = asyncio.run(run())["summary"]
    assert summary["total_wall_s"] < .5
    assert summary["outstanding_at_cutoff"] == 1 and summary["succeeded_observed"] == 0
    assert summary["poll_outcomes"]["observation_cancelled"] == 1


def test_driver_errors_cannot_disappear_into_a_successful_empty_report():
    def handler(request):
        raise RuntimeError("synthetic driver error")

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://127.0.0.1") as client:
            with pytest.raises(RuntimeError, match="synthetic driver"):
                await run_workload(client, workload())
    asyncio.run(run())


def test_production_targets_and_unmarked_apps_are_rejected():
    for url in ("https://example.com", "http://user:secret@localhost", "http://localhost/api", "http://localhost?key=x"):
        with pytest.raises(ValueError):
            validate_target(url)
    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"status": "ok"})),
                                     base_url="http://127.0.0.1") as client:
            with pytest.raises(ValueError, match="dedicated"):
                await preflight(client, workload(), False)
    asyncio.run(run())


def test_comparison_does_not_publish_improvement_percentages_for_different_data():
    result = {"workload_sha256": "same", "data_files": {"data": "one"},
              "runtime": {"mode": "mysql-redis-celery"}, "client": {}, "code": {"runner_sha256": "same"},
              "summary": {"accepted_responses_per_load_s": 10, "succeeded_tasks_per_total_s": 2,
                "outstanding_at_cutoff": 0, "uncertain_submission_outcomes": 0, "client_skipped": 0,
                "task_timings_ms": {key: {"p95": 100} for key in ("queue_wait", "execution", "server_end_to_end")}}}
    other = {**result, "data_files": {"data": "two"}}
    report, comparable = compare(result, other)
    assert not comparable and "NOT comparable" in report and "%" not in report
