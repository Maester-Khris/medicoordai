"""The eval-only host pin: every request names one OpenRouter host with no fallbacks, and a reply from any
other host fails the call, so a decision run cannot silently mix hosts."""
import asyncio
import json
import os
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import LLMMessage, ToolDefinition  # noqa: E402
from scripts.symptom_eval.pinned_client import HostPinnedOpenAIClient, pin_from_env  # noqa: E402
from scripts.symptom_eval.t7_clients import HostMismatchError  # noqa: E402

TOOL = ToolDefinition(name="triage_response", description="d", parameters={}, required=[])


class _FakeSdk:
    """Stands in for AsyncOpenAI: records the request, answers from a chosen host."""

    def __init__(self, answering_host: str | None) -> None:
        self.calls: list[dict] = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))
        self._host = answering_host

    async def _create(self, **kwargs) -> SimpleNamespace:
        self.calls.append(kwargs)
        message = SimpleNamespace(content="hi", tool_calls=None)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=message, finish_reason="stop")],
            usage=SimpleNamespace(prompt_tokens=10, completion_tokens=2),
            model_extra={"provider": self._host} if self._host else {},
        )


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-not-a-key")
    monkeypatch.setenv("OPENAI_MODEL", "openrouter/openai/gpt-oss-120b")


def _chat(client: HostPinnedOpenAIClient, force_tool: str | None = None):
    return asyncio.run(client.chat([LLMMessage(role="user", content="x")], tools=[TOOL], force_tool=force_tool))


def test_every_request_carries_the_pin_with_no_fallbacks() -> None:
    sdk = _FakeSdk("DeepInfra")
    client = HostPinnedOpenAIClient("deepinfra/bf16", "DeepInfra", sdk_client=sdk)
    _chat(client)
    _chat(client, force_tool="triage_response")
    assert [c["extra_body"] for c in sdk.calls] == [
        {"provider": {"order": ["deepinfra/bf16"], "allow_fallbacks": False}}
    ] * 2


def test_the_reply_is_returned_when_the_pinned_host_answers_case_insensitively() -> None:
    client = HostPinnedOpenAIClient("deepinfra/bf16", "DeepInfra", sdk_client=_FakeSdk("deepinfra"))
    assert _chat(client).content == "hi"


@pytest.mark.parametrize("host", ["Groq", None])
def test_another_host_or_no_host_fails_the_call(host: str | None) -> None:
    client = HostPinnedOpenAIClient("deepinfra/bf16", "DeepInfra", sdk_client=_FakeSdk(host))
    with pytest.raises(HostMismatchError):
        _chat(client)


def test_a_router_that_hides_the_host_is_accepted_only_when_the_host_is_not_required() -> None:
    """OmniRoute does not return the host to the client (it only logs it); OpenRouter enforces the pin."""
    lenient = HostPinnedOpenAIClient("deepinfra/bf16", "DeepInfra", sdk_client=_FakeSdk(None), require_host_in_reply=False)
    assert _chat(lenient).content == "hi"
    with pytest.raises(HostMismatchError):  # a host that IS named and is the wrong one still fails
        _chat(HostPinnedOpenAIClient("deepinfra/bf16", "DeepInfra", sdk_client=_FakeSdk("Groq"), require_host_in_reply=False))


@pytest.mark.parametrize("base_url,required", [
    ("https://openrouter.ai/api/v1", True), ("http://localhost:20128/v1", False), (None, False),
])
def test_the_host_is_required_in_the_reply_only_for_direct_openrouter(base_url, required) -> None:
    from scripts.symptom_eval.pinned_client import host_required_in_reply

    assert host_required_in_reply(base_url) is required


def test_the_pin_comes_from_one_env_value() -> None:
    assert pin_from_env({"EVAL_SYSTEM_HOST_PIN": "deepinfra/bf16:DeepInfra"}) == ("deepinfra/bf16", "DeepInfra")
    assert pin_from_env({}) is None
    assert pin_from_env({"EVAL_SYSTEM_HOST_PIN": "  "}) is None


@pytest.mark.parametrize("bad", ["deepinfra/bf16", ":DeepInfra", "deepinfra/bf16:", "a:b:c"])
def test_a_malformed_pin_is_refused_not_ignored(bad: str) -> None:
    with pytest.raises(ValueError):
        pin_from_env({"EVAL_SYSTEM_HOST_PIN": bad})


def test_the_adapter_uses_the_pinned_client_when_the_pin_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.symptom_eval import system_under_test as sut

    sentinel = _FakeSdk("DeepInfra")  # any object: the adapter only stores it on the agent
    monkeypatch.setenv("EVAL_SYSTEM_PROVIDER", "openai")
    monkeypatch.setenv("EVAL_SYSTEM_HOST_PIN", "deepinfra/bf16:DeepInfra")
    monkeypatch.setattr(sut, "build_pinned_client", lambda *a, **k: sentinel)
    assert sut.LiveLLMAgentAdapter("off")._agent._client is sentinel


def test_the_model_label_names_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    from scripts.symptom_eval.system_under_test import eval_system_model_label

    monkeypatch.setenv("EVAL_SYSTEM_PROVIDER", "openai")
    monkeypatch.setenv("OPENAI_BASE_URL", "http://localhost:20128/v1")
    monkeypatch.setenv("EVAL_SYSTEM_HOST_PIN", "deepinfra/bf16:DeepInfra")
    assert "deepinfra/bf16" in eval_system_model_label()
    assert json.dumps(eval_system_model_label())  # a plain string
