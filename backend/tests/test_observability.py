"""p3 可观测性：/metrics 导出、HTTP/任务指标、JSON 日志、LLM token 计量。"""
import json
import logging
from types import SimpleNamespace

import pytest

from aiops_platform.core import metrics
from aiops_platform.core.logging import JsonFormatter, request_id_var, task_id_var
from aiops_platform.modules.diagnosis.llm import MockLLM, OpenAICompatibleLLM


@pytest.fixture(autouse=True)
def _reset_metrics():
    """每个用例独立注册表，避免计数串扰。"""
    metrics.reset_metrics()
    yield
    metrics.reset_metrics()


def _metric_value(body: str, name: str, label_substring: str) -> float:
    for line in body.splitlines():
        if line.startswith(name + "{") and label_substring in line:
            return float(line.rsplit(" ", 1)[1])
    return 0.0


class _FakeCompletions:
    def create(self, **kwargs):
        if kwargs.get("stream"):
            delta = SimpleNamespace(content="hi")
            return iter(
                [
                    SimpleNamespace(choices=[SimpleNamespace(delta=delta)], usage=None),
                    SimpleNamespace(
                        choices=[],
                        usage=SimpleNamespace(prompt_tokens=5, completion_tokens=3),
                    ),
                ]
            )
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))],
            usage=SimpleNamespace(prompt_tokens=11, completion_tokens=7),
        )


class _FakeClient:
    def __init__(self):
        self.chat = SimpleNamespace(completions=_FakeCompletions())


def _fake_openai_llm() -> OpenAICompatibleLLM:
    """绕过 __init__（避免真实网络/依赖），注入伪客户端。"""
    llm = object.__new__(OpenAICompatibleLLM)
    llm._client = _FakeClient()
    llm._model = "fake-model"
    llm._temperature = 0.0
    return llm


def test_metrics_endpoint_exposes_core_series(client):
    client.get("/health")
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")

    body = resp.text
    for name in (
        "http_requests_total",
        "http_request_duration_seconds",
        "task_runs_total",
        "task_duration_seconds",
        "llm_requests_total",
        "llm_tokens_total",
        "knowledge_retrieval_total",
    ):
        assert name in body
    # 路由模板作为标签，避免 path 基数膨胀
    assert 'path="/health"' in body


def test_http_metrics_count_requests(client):
    before = _metric_value(client.get("/metrics").text, "http_requests_total", 'path="/health"')
    client.get("/health")
    after = _metric_value(client.get("/metrics").text, "http_requests_total", 'path="/health"')
    assert after == before + 1


def test_request_id_header(client):
    resp = client.get("/health")
    assert resp.headers.get("X-Request-ID")


def test_task_metrics_recorded():
    from aiops_platform.core.enums import TaskStatus
    from aiops_platform.db.models import TaskRun
    from aiops_platform.db.session import get_session_factory
    from aiops_platform.tasks.base import execute_managed_task

    db = get_session_factory()()
    try:
        db.add(TaskRun(task_id="t-metrics-1", task_type="unit_test", status=TaskStatus.PENDING.value))
        db.commit()
    finally:
        db.close()

    result = execute_managed_task("t-metrics-1", lambda _db, _task: ("OK", None))
    assert result["status"] == TaskStatus.SUCCEEDED.value

    body = metrics.render_metrics().decode()
    assert 'task_runs_total{status="succeeded",task_type="unit_test"}' in body
    assert 'task_duration_seconds_count{task_type="unit_test"}' in body


def test_json_formatter_includes_context():
    request_id_var.set("req-123")
    task_id_var.set("task-9")
    try:
        record = logging.LogRecord(
            "aiops_platform.test", logging.INFO, __file__, 1, "hello %s", ("world",), None
        )
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.set("")
        task_id_var.set("")

    assert payload["level"] == "INFO"
    assert payload["logger"] == "aiops_platform.test"
    assert payload["message"] == "hello world"
    assert payload["request_id"] == "req-123"
    assert payload["task_id"] == "task-9"
    assert payload["timestamp"].endswith("Z")


def test_mock_llm_counted_without_tokens():
    MockLLM(response="hi").complete("prompt")
    body = metrics.render_metrics().decode()
    assert 'llm_requests_total{model="mock",operation="complete",status="success"}' in body
    assert 'model="mock",token_type' not in body


def test_llm_complete_token_usage_recorded():
    assert _fake_openai_llm().complete("hi") == "ok"
    body = metrics.render_metrics().decode()
    assert _metric_value(body, "llm_tokens_total", 'model="fake-model",token_type="prompt"') == 11
    assert _metric_value(body, "llm_tokens_total", 'model="fake-model",token_type="completion"') == 7


def test_llm_stream_token_usage_recorded():
    assert "".join(_fake_openai_llm().stream("hi")) == "hi"
    body = metrics.render_metrics().decode()
    assert 'llm_requests_total{model="fake-model",operation="stream",status="success"}' in body
    assert _metric_value(body, "llm_tokens_total", 'model="fake-model",token_type="prompt"') == 5
    assert _metric_value(body, "llm_tokens_total", 'model="fake-model",token_type="completion"') == 3
