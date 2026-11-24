"""M6 LLM 客户端：可注入接口 + 确定性 Mock + OpenAI 兼容（DeepSeek）实现。

接口可注入使诊断图可在无网络/无 key 下单测（NFR-1 / FR-13）：
- MockLLM 用于离线测试与无 key 降级；
- OpenAICompatibleLLM 用于 live（DeepSeek）。
"""
from __future__ import annotations

import time
from typing import Iterator, Protocol

from ...config import get_settings
from ...core.metrics import record_llm_call

_MOCK_MODEL = "mock"


class LLMClient(Protocol):
    def complete(self, prompt: str, system: str | None = None) -> str: ...
    def stream(self, prompt: str, system: str | None = None) -> Iterator[str]: ...


_DEFAULT_SYSTEM = (
    "你是一个 AIOps 智能诊断助手。只能基于给定证据进行推断，"
    "不得补充证据中未出现的实体、指标值或日志内容；不确定处必须明确标注。"
)

_MOCK_RESPONSE = (
    "基于已收集的检测异常、根因候选、指标与拓扑证据，推断最可能的根因位于排名第一的候选实体，"
    "异常沿调用链向上游传播。由于日志与 trace 数据缺失，以上为候选推断而非已确认结论，"
    "需结合运行时日志进一步验证。"
)


class MockLLM:
    """确定性伪 LLM：忽略 prompt 内容返回固定文本，不联网、不伪造数据。"""

    def __init__(self, response: str | None = None):
        self._response = response or _MOCK_RESPONSE
        self.calls: list[dict] = []

    def complete(self, prompt: str, system: str | None = None) -> str:
        start = time.perf_counter()
        self.calls.append({"prompt": prompt, "system": system})
        record_llm_call(_MOCK_MODEL, "complete", "success", time.perf_counter() - start)
        return self._response

    def stream(self, prompt: str, system: str | None = None) -> Iterator[str]:
        start = time.perf_counter()
        self.calls.append({"prompt": prompt, "system": system, "stream": True})
        text = self._response
        try:
            if not text:
                return
            step = max(1, len(text) // 4)
            for i in range(0, len(text), step):
                yield text[i : i + step]
        finally:
            # Mock 不产生真实 token 用量，仅记录调用次数与耗时
            record_llm_call(_MOCK_MODEL, "stream", "success", time.perf_counter() - start)


class OpenAICompatibleLLM:
    """OpenAI 兼容客户端（默认 DeepSeek）。仅在配置了 LLM_API_KEY 时使用。"""

    def __init__(
        self,
        base_url: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        timeout: int | None = None,
        temperature: float | None = None,
    ):
        settings = get_settings()
        from openai import OpenAI  # 延迟导入

        self._client = OpenAI(
            base_url=base_url or settings.llm_base_url,
            api_key=api_key or settings.llm_api_key,
            timeout=timeout or settings.llm_timeout,
            max_retries=settings.llm_max_retries,
        )
        self._model = model or settings.llm_model
        self._temperature = settings.llm_temperature if temperature is None else temperature

    def _build_messages(self, prompt: str, system: str | None) -> list[dict]:
        messages: list[dict] = []
        sys_text = system or _DEFAULT_SYSTEM
        if sys_text:
            messages.append({"role": "system", "content": sys_text})
        messages.append({"role": "user", "content": prompt})
        return messages

    def complete(self, prompt: str, system: str | None = None) -> str:
        start = time.perf_counter()
        try:
            resp = self._client.chat.completions.create(
                model=self._model,
                messages=self._build_messages(prompt, system),
                temperature=self._temperature,
            )
        except Exception:
            record_llm_call(self._model, "complete", "error", time.perf_counter() - start)
            raise
        usage = getattr(resp, "usage", None)
        record_llm_call(
            self._model,
            "complete",
            "success",
            time.perf_counter() - start,
            prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
            completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
        )
        return resp.choices[0].message.content or ""

    def stream(self, prompt: str, system: str | None = None) -> Iterator[str]:
        start = time.perf_counter()
        usage = None
        status = "success"
        try:
            stream_resp = self._client.chat.completions.create(
                model=self._model,
                messages=self._build_messages(prompt, system),
                temperature=self._temperature,
                stream=True,
                # 流式默认不返回 usage；开启后末包携带 token 用量，便于计量
                stream_options={"include_usage": True},
            )
            for chunk in stream_resp:
                chunk_usage = getattr(chunk, "usage", None)
                if chunk_usage is not None:
                    usage = chunk_usage
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta.content
                if delta:
                    yield delta
        except Exception:
            status = "error"
            raise
        finally:
            record_llm_call(
                self._model,
                "stream",
                status,
                time.perf_counter() - start,
                prompt_tokens=getattr(usage, "prompt_tokens", 0) or 0,
                completion_tokens=getattr(usage, "completion_tokens", 0) or 0,
            )


def get_llm() -> LLMClient:
    """默认 LLM：配置了 api_key 用 live，否则降级 MockLLM（保证无 key 也能跑通）。"""
    settings = get_settings()
    if settings.llm_api_key:
        return OpenAICompatibleLLM()
    return MockLLM()
