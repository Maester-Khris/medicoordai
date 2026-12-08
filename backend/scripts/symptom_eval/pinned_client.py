"""Eval-only OpenRouter host pin for the system model.

A decision run must use one host: the same weights served by different hosts can answer differently and
cost differently. Every request names one host with no fallbacks, and a reply from any other host fails
the call (HostMismatchError) instead of being counted. Production code is untouched: the app's own OpenAI
client is wrapped here, never edited.
"""
import os
from collections.abc import Mapping
from typing import Any

from llm.openai_client import OpenAIClient
from scripts.symptom_eval.t7_clients import HostMismatchError, _extract_provider

PIN_ENV = "EVAL_SYSTEM_HOST_PIN"  # "<host tag>:<provider name>", for example "deepinfra/bf16:DeepInfra"


def pin_from_env(env: Mapping[str, str]) -> tuple[str, str] | None:
    """The pin as (host tag, provider name), None when unset. A malformed value is an error: a typo must
    never turn a pinned run into an unpinned one."""
    raw = (env.get(PIN_ENV) or "").strip()
    if not raw:
        return None
    parts = raw.split(":")
    if len(parts) != 2 or not parts[0].strip() or not parts[1].strip():
        raise ValueError(f"{PIN_ENV} must look like '<host tag>:<provider name>', got a different shape")
    return parts[0].strip(), parts[1].strip()


def host_required_in_reply(base_url: str | None) -> bool:
    """Only OpenRouter itself names the answering host in its reply. OmniRoute logs the host but strips
    it from the reply (checked 2026-12-04), so through OmniRoute the host is verified from its call log."""
    return "openrouter.ai" in (base_url or "")


class _PinnedCompletions:
    def __init__(self, completions: Any, host_tag: str, expected_provider: str, require_host: bool) -> None:
        self._completions = completions
        self._host_tag = host_tag
        self._expected = expected_provider
        self._require_host = require_host

    async def create(self, **kwargs: Any) -> Any:
        extra = dict(kwargs.pop("extra_body", None) or {})
        extra["provider"] = {"order": [self._host_tag], "allow_fallbacks": False}
        resp = await self._completions.create(extra_body=extra, **kwargs)
        answered = _extract_provider(resp)
        if (answered is None and self._require_host) or (answered is not None and answered.lower() != self._expected.lower()):
            raise HostMismatchError(
                f"Expected provider {self._expected!r} for host {self._host_tag!r}, got {answered!r}"
            )
        return resp


class _PinnedSdk:
    def __init__(self, sdk: Any, host_tag: str, expected_provider: str, require_host: bool) -> None:
        self.chat = type("Chat", (), {})()
        self.chat.completions = _PinnedCompletions(sdk.chat.completions, host_tag, expected_provider, require_host)


class HostPinnedOpenAIClient(OpenAIClient):
    def __init__(
        self, host_tag: str, expected_provider: str, *, sdk_client: Any = None, max_retries: int | None = 0,
        require_host_in_reply: bool = True,
    ) -> None:
        super().__init__(max_retries=max_retries)
        self._client = _PinnedSdk(sdk_client or self._client, host_tag, expected_provider, require_host_in_reply)


def build_pinned_client(host_tag: str, expected_provider: str, *, breaker: bool = False) -> Any:
    """The same guard stack the eval uses for an unpinned client (see services.llm_agent.build_guarded_client),
    with the pinned provider client at the bottom."""
    from config import llm_retry_attempts
    from llm.instrumented import InstrumentedLLMClient
    from llm.retry import RetryingLLMClient, shared_retry_budget

    inner = HostPinnedOpenAIClient(
        host_tag, expected_provider, require_host_in_reply=host_required_in_reply(os.environ.get("OPENAI_BASE_URL")),
    )
    client = RetryingLLMClient(inner, provider="openai", attempts=llm_retry_attempts(), budget=shared_retry_budget())
    return InstrumentedLLMClient(client, "openai")
