"""Shared scripted LLM client so safety gates exercise LLMAgent deterministically offline."""
import json

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition

HISTORY: list[dict[str, str]] = [
    {"role": "user", "content": "my stomach hurts"},
    {"role": "assistant", "content": "Since when?"},
    {"role": "user", "content": "since lunch"},
    {"role": "assistant", "content": "Anything else?"},
    {"role": "user", "content": "some nausea"},
    {"role": "assistant", "content": "Okay."},
]


class Scripted(BaseLLMClient):
    """Fake client replaying canned responses; strict mode catches unexpected extra model calls."""

    def __init__(self, *responses: LLMResponse, strict: bool = False) -> None:
        self._responses: list[LLMResponse] = list(responses)
        self._strict: bool = strict
        self.calls: int = 0

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        self.calls += 1
        if self._strict and self.calls > len(self._responses):
            raise AssertionError("scripted client exhausted")
        return self._responses[min(self.calls, len(self._responses)) - 1]


def triage_call(severity: str, reasoning: str = "r") -> LLMResponse:
    """Script a Pass-1 triage_response tool call without invoking a live provider."""
    call = {
        "id": "1",
        "name": "triage_response",
        "arguments": json.dumps(
            {"severity": severity, "reasoning": reasoning, "information_sufficient": True}
        ),
    }
    return LLMResponse(
        content=None, tool_calls=[call], finish_reason="tool_calls", model="fake", usage={}
    )


def text_reply(reply: str) -> LLMResponse:
    """Script a plain-text reply turn so tests control exact model wording."""
    return LLMResponse(
        content=reply, tool_calls=None, finish_reason="stop", model="fake", usage={}
    )
