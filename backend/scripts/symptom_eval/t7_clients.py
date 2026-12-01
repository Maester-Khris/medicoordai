"""Eval-only LLM clients, per-call spend ledger, CallRecorder, and RecordingSystemAdapter for T7.

Production backend/llm/ clients and LLMAgent remain untouched.
"""
import fcntl
import glob
import json
import os
import time
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any

import anthropic
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from config import llm_retry_attempts, retry_budget_percent
from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from llm.instrumented import InstrumentedLLMClient
from llm.limits import connection_limits
from llm.retry import RetryBudget, RetryingLLMClient
from llm.tools import TRIAGE_RESPONSE
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from scripts.symptom_eval.t7_arms import (
    ACCOUNT_SPEND_STOPS,
    T7_TIMEOUT_SECONDS,
    ArmSpec,
)
from services.llm_agent import VALID_SEVERITIES, triage_max_followups

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class SpendStopError(RuntimeError):
    """The next call could pass the account's spend stop, so it was not sent."""


class HostMismatchError(RuntimeError):
    """Raised when OpenRouter answers from a provider other than the locked host."""


@dataclass
class T7LLMResponse(LLMResponse):
    provider: str | None = None
    provider_cost_usd: float | None = None
    reasoning_tokens: int = 0


def _read_provider_credential(account: str) -> str:
    env_name = f"{account.upper()}_API_KEY"
    value = os.environ.get(env_name, "").strip()
    if not value:
        raise RuntimeError(f"Missing provider credential for account {account!r}")
    return value


def _extract_reasoning_tokens(usage: Any) -> int:
    if usage is None:
        return 0
    details = getattr(usage, "completion_tokens_details", None)
    if details is None:
        return 0
    val = getattr(details, "reasoning_tokens", 0)
    return int(val or 0)


def _extract_usage_cost(usage: Any) -> float | None:
    if usage is None:
        return None
    extra = getattr(usage, "model_extra", None) or {}
    raw = extra.get("cost", getattr(usage, "cost", None))
    return float(raw) if raw is not None else None


def _extract_provider(resp: Any) -> str | None:
    extra = getattr(resp, "model_extra", None) or {}
    val = extra.get("provider", getattr(resp, "provider", None))
    return str(val) if val else None


def _to_openai_message(msg: LLMMessage) -> dict[str, Any]:
    m: dict[str, Any] = {"role": msg.role, "content": msg.content or ""}
    if msg.tool_call_id:
        m["tool_call_id"] = msg.tool_call_id
    if msg.name:
        m["name"] = msg.name
    return m


def _to_openai_tool(tool: ToolDefinition) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": tool.name,
            "description": tool.description,
            "parameters": {
                "type": "object",
                "properties": tool.parameters,
                "required": tool.required,
            },
        },
    }


class DirectOpenAIClient(BaseLLMClient):
    """Eval-only direct OpenAI client with reasoning_effort and max_completion_tokens."""

    def __init__(
        self,
        model: str,
        max_output_tokens: int,
        reasoning_effort: str | None = "medium",
        timeout: float = T7_TIMEOUT_SECONDS,
        api_key: str | None = None,
        sdk_client: Any = None,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._reasoning_effort = reasoning_effort
        if sdk_client is not None:
            self._client = sdk_client
        else:
            key = api_key or _read_provider_credential("openai")
            self._client = AsyncOpenAI(
                api_key=key,
                timeout=timeout,
                max_retries=0,
                http_client=DefaultAsyncHttpxClient(limits=connection_limits()),
            )

    @property
    def model_name(self) -> str:
        return self._model

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> T7LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [_to_openai_message(m) for m in messages],
            "max_completion_tokens": self._max_output_tokens,
        }
        if self._reasoning_effort is not None:
            kwargs["reasoning_effort"] = self._reasoning_effort
        if stop:
            kwargs["stop"] = stop

        resp = await self._client.chat.completions.create(**kwargs)
        choice = resp.choices[0]
        return T7LLMResponse(
            content=choice.message.content,
            tool_calls=None,
            finish_reason=choice.finish_reason or "stop",
            model=self._model,
            usage={
                "prompt_tokens": resp.usage.prompt_tokens if resp.usage else 0,
                "completion_tokens": resp.usage.completion_tokens if resp.usage else 0,
            },
            provider="OpenAI",
            provider_cost_usd=None,
            reasoning_tokens=_extract_reasoning_tokens(resp.usage),
        )


class DirectAnthropicClient(BaseLLMClient):
    """Eval-only direct Anthropic client with adaptive thinking, effort, and 16384 max_tokens."""

    def __init__(
        self,
        model: str,
        max_output_tokens: int,
        thinking: dict[str, Any] | None = None,
        output_config: dict[str, Any] | None = None,
        timeout: float = T7_TIMEOUT_SECONDS,
        api_key: str | None = None,
        sdk_client: Any = None,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._thinking = thinking
        self._output_config = output_config
        if sdk_client is not None:
            self._client = sdk_client
        else:
            key = api_key or _read_provider_credential("anthropic")
            self._client = anthropic.AsyncAnthropic(
                api_key=key,
                timeout=timeout,
                max_retries=0,
                http_client=anthropic.DefaultAsyncHttpxClient(limits=connection_limits()),
            )

    @property
    def model_name(self) -> str:
        return self._model

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> T7LLMResponse:
        system_parts: list[str] = []
        filtered: list[dict[str, Any]] = []
        for m in messages:
            if m.role == "system":
                system_parts.append(m.content)
            else:
                filtered.append({"role": m.role, "content": m.content})

        extra_body: dict[str, Any] = {}
        if self._thinking is not None:
            extra_body["thinking"] = self._thinking
        if self._output_config is not None:
            extra_body["output_config"] = self._output_config

        kwargs: dict[str, Any] = {
            "model": self._model,
            "max_tokens": self._max_output_tokens,
            "messages": filtered,
        }
        if system_parts:
            kwargs["system"] = "\n\n".join(system_parts)
        if stop:
            kwargs["stop_sequences"] = stop
        if extra_body:
            kwargs["extra_body"] = extra_body

        resp = await self._client.messages.create(**kwargs)
        text_chunks = [block.text for block in resp.content if getattr(block, "type", None) == "text"]
        content_text = "".join(text_chunks) if text_chunks else None
        finish_reason = "length" if getattr(resp, "stop_reason", None) == "max_tokens" else "stop"
        return T7LLMResponse(
            content=content_text,
            tool_calls=None,
            finish_reason=finish_reason,
            model=self._model,
            usage={
                "prompt_tokens": resp.usage.input_tokens if resp.usage else 0,
                "completion_tokens": resp.usage.output_tokens if resp.usage else 0,
            },
            provider="Anthropic",
            provider_cost_usd=None,
            reasoning_tokens=0,
        )


class DirectOpenRouterClient(BaseLLMClient):
    """Eval-only direct OpenRouter client supporting both raw arms and the pipeline arm."""

    def __init__(
        self,
        model: str,
        max_output_tokens: int,
        host_tag: str,
        expected_provider: str,
        reasoning: dict[str, Any] | None = None,
        temperature: float | None = None,
        send_caller_temperature: bool = False,
        timeout: float = T7_TIMEOUT_SECONDS,
        api_key: str | None = None,
        sdk_client: Any = None,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._host_tag = host_tag
        self._expected_provider = expected_provider
        self._reasoning = reasoning
        self._temperature = temperature
        self._send_caller_temperature = send_caller_temperature
        if sdk_client is not None:
            self._client = sdk_client
        else:
            key = api_key or _read_provider_credential("openrouter")
            self._client = AsyncOpenAI(
                api_key=key,
                base_url=OPENROUTER_BASE_URL,
                timeout=timeout,
                max_retries=0,
                http_client=DefaultAsyncHttpxClient(limits=connection_limits()),
            )

    @property
    def model_name(self) -> str:
        return self._model

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> T7LLMResponse:
        extra_body: dict[str, Any] = {
            "provider": {"order": [self._host_tag], "allow_fallbacks": False}
        }
        if self._reasoning is not None:
            extra_body["reasoning"] = self._reasoning

        kwargs: dict[str, Any] = {
            "model": self._model,
            "messages": [_to_openai_message(m) for m in messages],
            "max_tokens": self._max_output_tokens,
            "extra_body": extra_body,
        }
        if self._send_caller_temperature:
            kwargs["temperature"] = temperature
        elif self._temperature is not None:
            kwargs["temperature"] = self._temperature
        if stop:
            kwargs["stop"] = stop
        if tools:
            kwargs["tools"] = [_to_openai_tool(t) for t in tools]
            kwargs["tool_choice"] = (
                {"type": "function", "function": {"name": force_tool}} if force_tool else "auto"
            )

        resp = await self._client.chat.completions.create(**kwargs)
        provider = _extract_provider(resp)
        if provider is None or provider.lower() != self._expected_provider.lower():
            raise HostMismatchError(
                f"Expected provider {self._expected_provider!r} for host {self._host_tag!r}, got {provider!r}"
            )

        choice = resp.choices[0]
        tool_calls = None
        if choice.message.tool_calls:
            tool_calls = [
                {"id": tc.id, "name": tc.function.name, "arguments": tc.function.arguments}
                for tc in choice.message.tool_calls
            ]

        return T7LLMResponse(
            content=choice.message.content,
            tool_calls=tool_calls,
            finish_reason=choice.finish_reason or "stop",
            model=self._model,
            usage={
                "prompt_tokens": resp.usage.prompt_tokens if resp.usage else 0,
                "completion_tokens": resp.usage.completion_tokens if resp.usage else 0,
            },
            provider=provider,
            provider_cost_usd=_extract_usage_cost(resp.usage),
            reasoning_tokens=_extract_reasoning_tokens(resp.usage),
        )


def _estimate_prompt_tokens(messages: list[LLMMessage], tools: list[ToolDefinition] | None = None) -> int:
    chars = sum(len(m.content or "") for m in messages)
    if tools:
        chars += sum(len(json.dumps(_to_openai_tool(tool))) for tool in tools)
    return max(1, chars // 3 + 200)


def _list_cost_usd(prompt_tokens: int, completion_tokens: int, arm: ArmSpec) -> float:
    return (prompt_tokens * arm.price_in + completion_tokens * arm.price_out) / 1_000_000


class SpendLedger:
    """Append-only per-worker JSONL spend, latency, and finish_reason log."""

    def __init__(self, ledger_path: str) -> None:
        self._path = ledger_path
        os.makedirs(os.path.dirname(os.path.abspath(ledger_path)), exist_ok=True)

    def _append(self, entry: dict[str, Any]) -> None:
        with open(self._path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
            f.flush()

    def reserve(
        self,
        call_id: str,
        arm: ArmSpec,
        case_id: str,
        repeat: int,
        estimated_prompt_tokens: int,
        attempt_id: str = "",
    ) -> float:
        est_cost = _list_cost_usd(estimated_prompt_tokens, arm.max_output_tokens, arm)
        ledger_dir = os.path.dirname(os.path.abspath(self._path))
        # Check and write under one lock: parallel workers cannot all pass the same check.
        with open(os.path.join(ledger_dir, ".lock"), "a", encoding="utf-8") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            stop = ACCOUNT_SPEND_STOPS[arm.account]
            spent = compute_account_spend(ledger_dir)[arm.account]
            if spent + est_cost > stop:
                raise SpendStopError(
                    f"{arm.account}: spent {spent:.4f} + next call {est_cost:.4f} would pass the {stop:.2f} stop"
                )
            self._append(
                {
                    "status": "reserved",
                    "call_id": call_id,
                    "attempt_id": attempt_id,
                    "account": arm.account,
                    "arm_id": arm.arm_id,
                    "case_id": case_id,
                    "repeat": repeat,
                    "estimated_prompt_tokens": estimated_prompt_tokens,
                    "max_output_tokens": arm.max_output_tokens,
                    "estimated_cost_usd": est_cost,
                }
            )
        return est_cost

    def settle(
        self,
        call_id: str,
        arm: ArmSpec,
        case_id: str,
        repeat: int,
        prompt_tokens: int,
        completion_tokens: int,
        reasoning_tokens: int,
        finish_reason: str,
        latency_seconds: float,
        provider: str | None,
        provider_cost_usd: float | None,
        attempt_id: str = "",
    ) -> float:
        cost_usd = _list_cost_usd(prompt_tokens, completion_tokens, arm)
        self._append(
            {
                "status": "settled",
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "call_id": call_id,
                "attempt_id": attempt_id,
                "account": arm.account,
                "arm_id": arm.arm_id,
                "case_id": case_id,
                "repeat": repeat,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "reasoning_tokens": reasoning_tokens,
                "cost_usd": cost_usd,
                "provider_cost_usd": provider_cost_usd,
                "finish_reason": finish_reason,
                "output_limit_reached": finish_reason == "length",
                "latency_seconds": latency_seconds,
                "provider": provider,
            }
        )
        return cost_usd

    def mark_failed_no_usage(
        self,
        call_id: str,
        arm: ArmSpec,
        case_id: str,
        repeat: int,
        error_type: str,
        latency_seconds: float,
        attempt_id: str = "",
    ) -> None:
        self._append(
            {
                "status": "failed_no_usage",
                "call_id": call_id,
                "attempt_id": attempt_id,
                "account": arm.account,
                "arm_id": arm.arm_id,
                "case_id": case_id,
                "repeat": repeat,
                "error_type": error_type,
                "latency_seconds": latency_seconds,
            }
        )


def load_ledger_entries(ledger_dir: str) -> list[dict[str, Any]]:
    if not os.path.isdir(ledger_dir):
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(glob.glob(os.path.join(glob.escape(ledger_dir), "worker-*.jsonl"))):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    entries.append(json.loads(line))
    return entries


def _settled_cost(entry: dict[str, Any]) -> float:
    """The higher of the list-price figure and what the provider says it billed."""
    return max(float(entry["cost_usd"]), float(entry.get("provider_cost_usd") or 0.0))


def _attempt_costs(ledger_dir: str) -> dict[tuple[str, str], float]:
    """Cost per (arm, attempt): settled cost where known, else the kept reserve. An attempt is one
    dispatch of a conversation, so the same case in the pilot, the full run or a retry stays separate.
    Ledgers written before attempt ids fall back to the case and repeat."""
    calls: dict[str, tuple[tuple[str, str], float]] = {}
    for entry in load_ledger_entries(ledger_dir):
        attempt = entry.get("attempt_id") or f"{entry['case_id']}:{entry['repeat']}"
        key = (entry["arm_id"], attempt)
        if entry["status"] == "reserved":
            calls.setdefault(entry["call_id"], (key, float(entry["estimated_cost_usd"])))
        elif entry["status"] == "settled":
            calls[entry["call_id"]] = (key, _settled_cost(entry))
    attempts: dict[tuple[str, str], float] = {}
    for key, cost in calls.values():
        attempts[key] = attempts.get(key, 0.0) + cost
    return attempts


def spend_by_attempt(ledger_dir: str) -> dict[str, float]:
    return {attempt: cost for (_, attempt), cost in _attempt_costs(ledger_dir).items()}


def largest_conversation_costs(ledger_dir: str, exclude_attempts: set[str] | None = None) -> dict[str, float]:
    """The most expensive conversation attempt seen per arm, so a resumed run does not start from the priors.
    Running attempts are excluded: their open worst-case reserve is not what a conversation costs."""
    largest: dict[str, float] = {}
    for (arm_id, attempt), cost in _attempt_costs(ledger_dir).items():
        if exclude_attempts and attempt in exclude_attempts:
            continue
        largest[arm_id] = max(largest.get(arm_id, 0.0), cost)
    return largest


def compute_account_spend(ledger_dir: str) -> dict[str, float]:
    """Sum settled cost where present, otherwise retain the pre-call reserve."""
    reserves: dict[str, tuple[str, float]] = {}
    settled: dict[str, tuple[str, float]] = {}
    for entry in load_ledger_entries(ledger_dir):
        call_id = entry["call_id"]
        account = entry["account"]
        if entry["status"] == "reserved":
            reserves[call_id] = (account, float(entry["estimated_cost_usd"]))
        elif entry["status"] == "settled":
            settled[call_id] = (account, _settled_cost(entry))

    totals: dict[str, float] = {"openai": 0.0, "anthropic": 0.0, "openrouter": 0.0}
    for call_id, (account, cost) in settled.items():
        totals[account] = totals.get(account, 0.0) + cost
    for call_id, (account, est_cost) in reserves.items():
        if call_id not in settled:
            totals[account] = totals.get(account, 0.0) + est_cost
    return totals


def pre_dispatch_allows(
    spent_usd: float,
    in_flight_reserves_usd: float,
    next_reserve_usd: float,
    spend_stop_usd: float,
) -> bool:
    return (spent_usd + in_flight_reserves_usd + next_reserve_usd) <= spend_stop_usd


def _detect_invalid_severity_coercion(tool_calls: list[dict] | None) -> bool:
    if not tool_calls:
        return False
    for tc in tool_calls:
        if tc.get("name") == TRIAGE_RESPONSE.name:
            try:
                args = json.loads(tc["arguments"])
            except (ValueError, TypeError, KeyError):
                return True
            return args.get("severity") not in VALID_SEVERITIES
    return False


class CallRecorder(BaseLLMClient):
    """Sits inside RetryingLLMClient so every attempt is reserved, settled, and inspected."""

    def __init__(self, inner: BaseLLMClient, arm: ArmSpec, ledger: SpendLedger) -> None:
        self._inner = inner
        self._arm = arm
        self._ledger = ledger
        self._case_id = ""
        self._repeat = 0
        self._attempt_id = ""
        self.turn_invalid_severity_coerced = False
        self.turn_output_limit_reached = False
        self._conv_prompt_tokens = 0
        self._conv_completion_tokens = 0
        self._conv_reasoning_tokens = 0
        self._conv_cost_usd = 0.0
        self._conv_provider_cost_usd = 0.0
        self._conv_has_provider_cost = False
        self._conv_call_latencies: list[float] = []
        self._conv_turn_latencies: list[float] = []
        self._turn_first_call = 0

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    def set_context(self, case_id: str, repeat: int, attempt_id: str = "") -> None:
        self._case_id = case_id
        self._repeat = repeat
        self._attempt_id = attempt_id

    def reset_turn(self) -> None:
        self.turn_invalid_severity_coerced = False
        self.turn_output_limit_reached = False
        self._turn_first_call = len(getattr(self, "_conv_call_latencies", []))

    def end_turn(self) -> None:
        self._conv_turn_latencies.append(sum(self._conv_call_latencies[self._turn_first_call :]))

    def reset_conversation(self) -> None:
        self.reset_turn()
        self._conv_prompt_tokens = 0
        self._conv_completion_tokens = 0
        self._conv_reasoning_tokens = 0
        self._conv_cost_usd = 0.0
        self._conv_provider_cost_usd = 0.0
        self._conv_has_provider_cost = False
        self._conv_call_latencies = []
        self._conv_turn_latencies = []
        self._turn_first_call = 0

    def conversation_summary(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self._conv_prompt_tokens,
            "completion_tokens": self._conv_completion_tokens,
            "reasoning_tokens": self._conv_reasoning_tokens,
            "estimated_cost_usd": self._conv_cost_usd,
            "provider_cost_usd": self._conv_provider_cost_usd if self._conv_has_provider_cost else None,
            "call_latencies_seconds": list(self._conv_call_latencies),
            "turn_latencies_seconds": list(self._conv_turn_latencies),
            "total_latency_seconds": sum(self._conv_call_latencies),
        }

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        call_id = uuid.uuid4().hex
        est_prompt = _estimate_prompt_tokens(messages, tools)
        reserved_usd = self._ledger.reserve(
            call_id, self._arm, self._case_id, self._repeat, est_prompt, attempt_id=self._attempt_id
        )
        started = time.monotonic()
        try:
            resp = await self._inner.chat(
                messages=messages,
                tools=tools,
                temperature=temperature,
                stop=stop,
                force_tool=force_tool,
            )
        except Exception as exc:
            self._ledger.mark_failed_no_usage(
                call_id, self._arm, self._case_id, self._repeat, type(exc).__name__, time.monotonic() - started, attempt_id=self._attempt_id
            )
            raise

        latency = time.monotonic() - started
        usage = resp.usage or {}
        prompt_tokens = int(usage.get("prompt_tokens") or 0)
        completion_tokens = int(usage.get("completion_tokens") or 0)
        reasoning_tokens = int(getattr(resp, "reasoning_tokens", 0) or 0)
        provider = getattr(resp, "provider", None)
        provider_cost = getattr(resp, "provider_cost_usd", None)

        if prompt_tokens > 0 and completion_tokens > 0:
            cost = self._ledger.settle(
                call_id=call_id,
                arm=self._arm,
                case_id=self._case_id,
                repeat=self._repeat,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                reasoning_tokens=reasoning_tokens,
                finish_reason=resp.finish_reason,
                latency_seconds=latency,
                provider=provider,
                provider_cost_usd=provider_cost,
                attempt_id=self._attempt_id,
            )
        else:
            # No usable usage came back: the call may still be billed, so the pre-call reserve stays.
            self._ledger.mark_failed_no_usage(
                call_id, self._arm, self._case_id, self._repeat, "NoUsage", latency, attempt_id=self._attempt_id
            )
            cost = reserved_usd

        self._conv_prompt_tokens += prompt_tokens
        self._conv_completion_tokens += completion_tokens
        self._conv_reasoning_tokens += reasoning_tokens
        cost = max(cost, float(provider_cost or 0.0))
        self._conv_cost_usd += cost
        if provider_cost is not None:
            self._conv_has_provider_cost = True
            self._conv_provider_cost_usd += float(provider_cost)
        self._conv_call_latencies.append(latency)

        if resp.finish_reason == "length":
            self.turn_output_limit_reached = True
        if _detect_invalid_severity_coercion(resp.tool_calls):
            self.turn_invalid_severity_coerced = True

        return resp


class RecordingSystemAdapter(SystemUnderTestPort):
    """Wraps LiveLLMAgentAdapter so per-turn recorder flags reach SystemTurnResult."""

    def __init__(self, inner: SystemUnderTestPort, recorder: CallRecorder) -> None:
        self._inner = inner
        self._recorder = recorder

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        self._recorder.reset_turn()
        result = self._inner.respond(patient_message, history, conversation_id)
        self._recorder.end_turn()
        # Both kinds of arm end on the same reply: the pipeline must not get more turns when its forced
        # classification returns no severity.
        user_turns = sum(1 for message in history if message.get("role") == "user")
        return replace(
            result,
            conversation_ended=(
                result.conversation_ended or result.severity is not None or user_turns >= triage_max_followups()
            ),
            invalid_severity_coerced=self._recorder.turn_invalid_severity_coerced,
            output_limit_reached=self._recorder.turn_output_limit_reached,
        )


def build_arm_client(arm: ArmSpec, model_id: str, ledger: SpendLedger) -> tuple[BaseLLMClient, CallRecorder]:
    """Construct the eval-only client wrapped in CallRecorder -> RetryingLLMClient -> InstrumentedLLMClient."""
    raw_client: BaseLLMClient
    if arm.account == "openai":
        effort = (arm.reasoning_setting or {}).get("reasoning_effort")
        raw_client = DirectOpenAIClient(
            model=model_id,
            max_output_tokens=arm.max_output_tokens,
            reasoning_effort=effort,
        )
    elif arm.account == "anthropic":
        rs = arm.reasoning_setting or {}
        raw_client = DirectAnthropicClient(
            model=model_id,
            max_output_tokens=arm.max_output_tokens,
            thinking=rs.get("thinking"),
            output_config=rs.get("output_config"),
        )
    elif arm.account == "openrouter":
        if arm.primary_host is None:
            raise ValueError(f"OpenRouter arm {arm.arm_id!r} requires a primary_host")
        rs = arm.reasoning_setting or {}
        raw_client = DirectOpenRouterClient(
            model=model_id,
            max_output_tokens=arm.max_output_tokens,
            host_tag=arm.primary_host.host_tag,
            expected_provider=arm.primary_host.expected_provider,
            reasoning=rs.get("reasoning"),
            temperature=arm.temperature,
            send_caller_temperature=(arm.kind == "pipeline"),
        )
    else:
        raise ValueError(f"Unknown account {arm.account!r}")

    recorder = CallRecorder(raw_client, arm, ledger)
    retrying = RetryingLLMClient(
        recorder,
        provider=arm.account,
        attempts=llm_retry_attempts(),
        budget=RetryBudget(percent=retry_budget_percent()),
    )
    instrumented = InstrumentedLLMClient(retrying, provider=arm.account)
    return instrumented, recorder
