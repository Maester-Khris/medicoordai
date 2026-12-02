import asyncio
from pathlib import Path

import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from llm.retry import RetryingLLMClient
from scripts.symptom_eval.confusion_matrix import ConfusionMatrixRow
from scripts.symptom_eval.t7_arms import ARM_BY_ID, T7_ARMS
from scripts.symptom_eval.t7_cli import (
    T7CheckpointRecord,
    T7ShardStore,
    generate_report,
    round_robin_jobs,
)
from scripts.symptom_eval.t7_clients import CallRecorder, SpendLedger, T7LLMResponse


class _FlakyClient(BaseLLMClient):
    def __init__(self, outcomes: list[Exception | T7LLMResponse]) -> None:
        self._outcomes = list(outcomes)
        self.calls = 0

    @property
    def model_name(self) -> str:
        return "flaky"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        out = self._outcomes[min(self.calls, len(self._outcomes) - 1)]
        self.calls += 1
        if isinstance(out, Exception):
            raise out
        return out


class _HttpError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _ok_resp() -> T7LLMResponse:
    return T7LLMResponse(
        content="SEVERITY: emergent",
        tool_calls=None,
        finish_reason="stop",
        model="flaky",
        usage={"prompt_tokens": 10, "completion_tokens": 5},
    )


def test_retrying_wrapper_retries_429_5xx_and_never_retries_400_or_timeout(tmp_path) -> None:
    async def _no_sleep(_: float) -> None:
        return None

    for arm_id in ("raw-gpt6-luna", "raw-haiku-55", "raw-deepseek-flash"):
        arm = ARM_BY_ID[arm_id]
        ledger = SpendLedger(str(tmp_path / f"{arm_id}.jsonl"))

        # 429 then OK succeeds on attempt 2
        flaky_429 = _FlakyClient([_HttpError(429), _ok_resp()])
        client = RetryingLLMClient(
            CallRecorder(flaky_429, arm, ledger),
            provider=arm.account,
            attempts=2,
            sleep=_no_sleep,
        )
        resp = asyncio.run(client.chat([LLMMessage("user", "hi")]))
        assert resp.content == "SEVERITY: emergent"
        assert flaky_429.calls == 2

        # 400 never retried
        flaky_400 = _FlakyClient([_HttpError(400), _ok_resp()])
        client_400 = RetryingLLMClient(
            CallRecorder(flaky_400, arm, ledger),
            provider=arm.account,
            attempts=2,
            sleep=_no_sleep,
        )
        with pytest.raises(_HttpError):
            asyncio.run(client_400.chat([LLMMessage("user", "hi")]))
        assert flaky_400.calls == 1

        # Timeout never retried
        flaky_to = _FlakyClient([TimeoutError("timeout"), _ok_resp()])
        client_to = RetryingLLMClient(
            CallRecorder(flaky_to, arm, ledger),
            provider=arm.account,
            attempts=2,
            sleep=_no_sleep,
        )
        with pytest.raises(TimeoutError):
            asyncio.run(client_to.chat([LLMMessage("user", "hi")]))
        assert flaky_to.calls == 1


def test_round_robin_job_order_interleaves_arms() -> None:
    jobs = round_robin_jobs(["a", "b"], ["1", "2"], repeats=2)
    assert jobs == [
        ("a", "1", 0), ("b", "1", 0),
        ("a", "2", 0), ("b", "2", 0),
        ("a", "1", 1), ("b", "1", 1),
        ("a", "2", 1), ("b", "2", 1),
    ]


def test_checkpoint_roundtrip_preserves_diagnostic_fields_across_resume(tmp_path) -> None:
    from scripts.symptom_eval.t7_cli import _write_manifests

    _write_manifests(str(tmp_path), "full", list(T7_ARMS), repeats=2, dry_run=True)  # reports need them
    store = T7ShardStore(str(tmp_path), "full", worker_id=0)
    rec = T7CheckpointRecord(
        status="done",
        arm_id="raw-gpt6-luna",
        variant="lay",
        case_id="5",
        repeat=0,
        completed_at="2026-11-30T12:00:00+00:00",
        confusion_row=ConfusionMatrixRow("5", "emergent", "emergent", True, False).__dict__,
        parse_status="valid",
        severity_line_was_last=False,
        invalid_severity_coerced=False,
        output_limit_reached=True,
        final_reasoning=None,
        prompt_tokens=100,
        completion_tokens=40,
        reasoning_tokens=15,
        estimated_cost_usd=0.00003,
        provider_cost_usd=None,
        total_latency_seconds=1.25,
        call_latencies_seconds=[1.25],
        transcript=[
            {
                "turn_index": 0,
                "patient_message": "msg",
                "system_response": "SEVERITY: emergent\nnote",
                "graph_context_matched": False,
                "cap_reached": False,
                "tokens_used": 140,
                "complaint_name": None,
                "parse_status": "valid",
                "severity_line_was_last": False,
                "invalid_severity_coerced": False,
                "output_limit_reached": True,
            }
        ],
    )
    store.append_done(rec)
    store.append_error("raw-gpt6-luna", "13", 0, "RuntimeError")

    reloaded = T7ShardStore(str(tmp_path), "full").load_arm("raw-gpt6-luna")
    assert len(reloaded) == 1
    r = reloaded[0]
    assert r.parse_status == "valid"
    assert r.severity_line_was_last is False
    assert r.invalid_severity_coerced is False
    assert r.output_limit_reached is True
    assert ("raw-gpt6-luna", "5", 0) in T7ShardStore(str(tmp_path), "full").load_all_done_keys()
    assert ("raw-gpt6-luna", "13", 0) not in T7ShardStore(str(tmp_path), "full").load_all_done_keys()

    report_path = str(tmp_path / "diag-report.md")
    generate_report(str(tmp_path), report_path, repeats=2)
    report_text = Path(report_path).read_text(encoding="utf-8")
    assert "raw-gpt6-luna(5, rep=0)" in report_text
    assert "| raw-gpt6-luna | 1 |" in report_text
