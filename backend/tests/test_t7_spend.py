import asyncio

import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from scripts.symptom_eval.t7_arms import ARM_BY_ID
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    SpendLedger,
    T7LLMResponse,
    compute_account_spend,
    load_ledger_entries,
    pre_dispatch_allows,
)


class _ReturningClient(BaseLLMClient):
    def __init__(self, resp: T7LLMResponse | Exception) -> None:
        self._resp = resp

    @property
    def model_name(self) -> str:
        return "stub"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        if isinstance(self._resp, Exception):
            raise self._resp
        return self._resp


def test_ledger_reserve_replaced_on_settle_and_retained_on_timeout(tmp_path) -> None:
    ledger_dir = tmp_path / "ledger"
    ledger_dir.mkdir()
    ledger = SpendLedger(str(ledger_dir / "worker-0.jsonl"))
    arm = ARM_BY_ID["raw-gpt54-mini"]  # $0.75/1M in, $4.50/1M out, max_output_tokens=8192

    # Successful call settles with real usage cost
    ok_resp = T7LLMResponse(
        content="hi",
        tool_calls=None,
        finish_reason="stop",
        model="gpt-5.4-mini-2026-03-17",
        usage={"prompt_tokens": 1000, "completion_tokens": 500},
    )
    rec_ok = CallRecorder(_ReturningClient(ok_resp), arm, ledger)
    rec_ok.set_context("5", 0)
    asyncio.run(rec_ok.chat([LLMMessage("user", "hello")]))

    expected_ok_cost = (1000 * 0.75 + 500 * 4.50) / 1_000_000
    spent = compute_account_spend(str(ledger_dir))
    assert spent["openai"] == pytest.approx(expected_ok_cost)

    # Timed-out call retains pre-call reserve (bounded by max_output_tokens=8192)
    rec_fail = CallRecorder(_ReturningClient(TimeoutError("timed out")), arm, ledger)
    rec_fail.set_context("13", 0)
    with pytest.raises(TimeoutError):
        asyncio.run(rec_fail.chat([LLMMessage("user", "hello")]))

    entries = load_ledger_entries(str(ledger_dir))
    reserved_fail = next(e for e in entries if e["status"] == "reserved" and e["case_id"] == "13")
    failed_entry = next(e for e in entries if e["status"] == "failed_no_usage" and e["case_id"] == "13")
    assert failed_entry["call_id"] == reserved_fail["call_id"]
    assert reserved_fail["estimated_cost_usd"] > 8192 * 4.50 / 1_000_000

    spent_after = compute_account_spend(str(ledger_dir))
    assert spent_after["openai"] == pytest.approx(expected_ok_cost + reserved_fail["estimated_cost_usd"])


def test_pre_dispatch_spend_gate() -> None:
    assert pre_dispatch_allows(spent_usd=4.00, in_flight_reserves_usd=0.30, next_reserve_usd=0.10, spend_stop_usd=4.50)
    assert not pre_dispatch_allows(spent_usd=4.00, in_flight_reserves_usd=0.45, next_reserve_usd=0.10, spend_stop_usd=4.50)


@pytest.mark.parametrize("usage", [{}, {"prompt_tokens": 0, "completion_tokens": 0}])
def test_a_successful_reply_without_usage_keeps_the_reserve(tmp_path, usage) -> None:
    ledger = SpendLedger(str(tmp_path / "worker-0.jsonl"))
    arm = ARM_BY_ID["raw-gpt54-mini"]
    reply = T7LLMResponse(content="hi", tool_calls=None, finish_reason="stop", model="m", usage=usage)
    recorder = CallRecorder(_ReturningClient(reply), arm, ledger)
    asyncio.run(recorder.chat([LLMMessage("user", "hello")]))

    reserve = load_ledger_entries(str(tmp_path))[0]["estimated_cost_usd"]
    assert reserve > 0
    assert compute_account_spend(str(tmp_path))["openai"] == pytest.approx(reserve)
    assert recorder.conversation_summary()["estimated_cost_usd"] == pytest.approx(reserve)


def test_the_reserve_counts_tool_definitions(tmp_path) -> None:
    arm = ARM_BY_ID["pipeline-gpt-oss"]
    tool = ToolDefinition(name="t", description="d" * 3000, parameters={}, required=[])
    reply = T7LLMResponse(content="hi", tool_calls=None, finish_reason="stop", model="m",
                          usage={"prompt_tokens": 1, "completion_tokens": 1})
    recorder = CallRecorder(_ReturningClient(reply), arm, SpendLedger(str(tmp_path / "worker-0.jsonl")))
    asyncio.run(recorder.chat([LLMMessage("user", "hello")]))
    asyncio.run(recorder.chat([LLMMessage("user", "hello")], tools=[tool]))

    plain, with_tool = [e["estimated_prompt_tokens"] for e in load_ledger_entries(str(tmp_path)) if e["status"] == "reserved"]
    assert with_tool >= plain + 1000
