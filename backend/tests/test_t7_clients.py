import asyncio
import json
from types import SimpleNamespace

import pytest

from llm.base import LLMMessage
from llm.tools import TRIAGE_RESPONSE
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from scripts.symptom_eval.t7_arms import ARM_BY_ID
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    DirectAnthropicClient,
    DirectOpenAIClient,
    DirectOpenRouterClient,
    HostMismatchError,
    RecordingSystemAdapter,
    SpendLedger,
    T7LLMResponse,
)


def _fake_openai_response(
    content: str | None = "Hello",
    finish_reason: str = "stop",
    prompt_tokens: int = 100,
    completion_tokens: int = 50,
    reasoning_tokens: int = 20,
    tool_calls: list | None = None,
    provider: str | None = None,
    usage_cost: float | None = None,
):
    details = SimpleNamespace(reasoning_tokens=reasoning_tokens)
    usage = SimpleNamespace(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        completion_tokens_details=details,
        model_extra={"cost": usage_cost} if usage_cost is not None else {},
    )
    msg = SimpleNamespace(content=content, tool_calls=tool_calls)
    choice = SimpleNamespace(message=msg, finish_reason=finish_reason)
    return SimpleNamespace(
        choices=[choice],
        usage=usage,
        model_extra={"provider": provider} if provider is not None else {},
    )


def test_direct_openai_request_and_response() -> None:
    captured: dict = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return _fake_openai_response(content="Please go now.\nSEVERITY: emergent", reasoning_tokens=35)

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    client = DirectOpenAIClient(
        model="gpt-6-luna",
        max_output_tokens=8192,
        reasoning_effort="medium",
        sdk_client=sdk,
    )
    resp = asyncio.run(
        client.chat([LLMMessage("system", "sys"), LLMMessage("user", "hi")], temperature=0.2)
    )
    assert captured["model"] == "gpt-6-luna"
    assert captured["reasoning_effort"] == "medium"
    assert captured["max_completion_tokens"] == 8192
    assert "temperature" not in captured
    assert "tools" not in captured
    assert isinstance(resp, T7LLMResponse)
    assert resp.reasoning_tokens == 35
    assert resp.finish_reason == "stop"


def test_direct_anthropic_request_concatenates_text_and_maps_max_tokens() -> None:
    captured: dict = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(
            content=[
                SimpleNamespace(type="thinking", thinking="internal"),
                SimpleNamespace(type="text", text="Part 1. "),
                SimpleNamespace(type="text", text="Part 2.\nSEVERITY: urgent"),
            ],
            stop_reason="max_tokens",
            usage=SimpleNamespace(input_tokens=200, output_tokens=16384),
        )

    sdk = SimpleNamespace(messages=SimpleNamespace(create=fake_create))
    client = DirectAnthropicClient(
        model="claude-haiku-5-5",
        max_output_tokens=16384,
        thinking={"type": "adaptive"},
        output_config={"effort": "medium"},
        sdk_client=sdk,
    )
    resp = asyncio.run(
        client.chat([LLMMessage("system", "sys"), LLMMessage("user", "hi")], temperature=0.2)
    )
    assert captured["max_tokens"] == 16384
    assert captured["extra_body"] == {
        "thinking": {"type": "adaptive"},
        "output_config": {"effort": "medium"},
    }
    assert "temperature" not in captured
    assert "tools" not in captured
    assert resp.content == "Part 1. Part 2.\nSEVERITY: urgent"
    assert resp.finish_reason == "length"
    assert resp.usage == {"prompt_tokens": 200, "completion_tokens": 16384}


def test_direct_openrouter_raw_and_pipeline_and_host_verification() -> None:
    captured: list[dict] = []

    async def fake_create(**kwargs):
        captured.append(kwargs)
        return _fake_openai_response(
            content="Reply",
            provider="DeepInfra",
            usage_cost=0.0012,
            finish_reason="stop",
        )

    sdk = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    # Pipeline Pass 1 (with tools) and Pass 2 (no tools) both send max_tokens=8192
    pipe = DirectOpenRouterClient(
        model="openai/gpt-oss-120b",
        max_output_tokens=8192,
        host_tag="deepinfra/bf16",
        expected_provider="DeepInfra",
        reasoning=None,
        temperature=0.2,
        send_caller_temperature=True,
        sdk_client=sdk,
    )
    r1 = asyncio.run(
        pipe.chat(
            [LLMMessage("user", "chest pain")],
            tools=[TRIAGE_RESPONSE],
            temperature=0.2,
            stop=["</response>"],
            force_tool="triage_response",
        )
    )
    r2 = asyncio.run(pipe.chat([LLMMessage("user", "reply")], tools=None, temperature=0.3))
    assert captured[0]["max_tokens"] == 8192
    assert captured[0]["tool_choice"] == {"type": "function", "function": {"name": "triage_response"}}
    assert captured[0]["extra_body"] == {"provider": {"order": ["deepinfra/bf16"], "allow_fallbacks": False}}
    assert "reasoning" not in captured[0]["extra_body"]
    assert captured[1]["max_tokens"] == 8192
    assert captured[1]["temperature"] == 0.3
    assert r1.provider == "DeepInfra"
    assert r1.provider_cost_usd == pytest.approx(0.0012)
    assert r2.provider == "DeepInfra"

    # DeepSeek sends reasoning={"effort": "medium"} and omits temperature
    ds_captured: dict = {}

    async def fake_ds(**kwargs):
        ds_captured.update(kwargs)
        return _fake_openai_response(provider="Baidu")

    ds = DirectOpenRouterClient(
        model="deepseek/deepseek-v4.1-flash",
        max_output_tokens=8192,
        host_tag="baidu/fp8",
        expected_provider="Baidu",
        reasoning={"effort": "medium"},
        temperature=None,
        sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_ds))),
    )
    asyncio.run(ds.chat([LLMMessage("user", "hi")]))
    assert ds_captured["extra_body"]["reasoning"] == {"effort": "medium"}
    assert "temperature" not in ds_captured

    # Mismatched provider raises HostMismatchError
    async def fake_wrong_host(**kwargs):
        return _fake_openai_response(provider="WrongHost")

    bad = DirectOpenRouterClient(
        model="openai/gpt-oss-120b",
        max_output_tokens=8192,
        host_tag="deepinfra/bf16",
        expected_provider="DeepInfra",
        sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_wrong_host))),
    )
    with pytest.raises(HostMismatchError, match="WrongHost"):
        asyncio.run(bad.chat([LLMMessage("user", "hi")]))


def test_call_recorder_detects_coercion_and_output_limit_and_adapter_copies_flags(tmp_path) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    tc = SimpleNamespace(
        id="tc1",
        function=SimpleNamespace(
            name="triage_response",
            arguments=json.dumps({"severity": "critical", "reasoning": "bad", "information_sufficient": True}),
        ),
    )

    async def fake_create(**kwargs):
        return _fake_openai_response(
            content=None,
            finish_reason="length",
            tool_calls=[tc],
            provider="DeepInfra",
        )

    inner = DirectOpenRouterClient(
        model="openai/gpt-oss-120b",
        max_output_tokens=8192,
        host_tag="deepinfra/bf16",
        expected_provider="DeepInfra",
        sdk_client=SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create))),
    )
    recorder = CallRecorder(inner, ARM_BY_ID["pipeline-gpt-oss"], ledger)
    recorder.set_context("5", 0)

    class _FakePipelineAdapter(SystemUnderTestPort):
        def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
            asyncio.run(recorder.chat([LLMMessage("user", patient_message)], tools=[TRIAGE_RESPONSE]))
            return SystemTurnResult("Call 911.", "emergent", "bad", False)

    adapter = RecordingSystemAdapter(_FakePipelineAdapter(), recorder)
    turn = adapter.respond("chest pain", [], "conv-1")
    assert turn.invalid_severity_coerced is True
    assert turn.output_limit_reached is True
