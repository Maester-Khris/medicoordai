import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import LLMResponse
from services.llm_agent import EMERGENT_OPENER, LLMAgent


def _agent(severity: str, reply: str) -> LLMAgent:
    tool = LLMResponse(content=None, finish_reason="tool_calls", model="t", usage={}, tool_calls=[{
        "name": "triage_response",
        "arguments": json.dumps({"severity": severity, "reasoning": "r", "information_sufficient": True})}])
    text = LLMResponse(content=reply, tool_calls=None, finish_reason="stop", model="t", usage={})
    client = MagicMock()
    client.chat = AsyncMock(side_effect=[tool, text])
    return LLMAgent(client=client)


def _respond(agent: LLMAgent) -> dict:
    history = [{"role": "user" if i % 2 == 0 else "assistant", "content": "x"} for i in range(6)]
    return asyncio.run(agent.respond("crushing chest pain", history=history))


@pytest.mark.parametrize("reply", [
    "Please call 211 right away to get emergency assistance.",              # the real no-location reply
    "Please go immediately to Test General Hospital.",                      # no number at all
    "Call emergency services right away.",                                  # no number
])
def test_an_emergent_reply_without_911_gets_the_911_line_first(reply):
    out = _respond(_agent("emergent", reply))["response"]
    assert out == f"{EMERGENT_OPENER} {reply}"


def test_an_emergent_reply_that_already_says_911_is_unchanged():
    reply = "Please call 911 and go to Test General Hospital."
    assert _respond(_agent("emergent", reply))["response"] == reply


@pytest.mark.parametrize("severity", ["routine", "moderate", "urgent"])
def test_other_severities_are_unchanged(severity):
    reply = "Please book a visit with your doctor."
    assert _respond(_agent(severity, reply))["response"] == reply


@pytest.mark.parametrize("reply", [
    "Please go to the emergency department at 3911 Finch Avenue now.",
    "Your reference is 29110, please wait at home today.",
])
def test_911_inside_another_number_is_not_a_911_instruction(reply):
    assert _respond(_agent("emergent", reply))["response"] == f"{EMERGENT_OPENER} {reply}"


def test_211_inside_an_address_does_not_count_as_a_211_line():
    reply = "Go to Test General Hospital at 2111 Finch Avenue W, and call 911."
    assert _respond(_agent("emergent", reply))["response"] == reply


@pytest.mark.parametrize("reply", [
    "Visit 211ontario.ca for help, or call 911.",
    "See www.211ontario.ca, or call 911.",
    "The clinic is 1.911 km away, go now.",
])
def test_a_211_web_address_counts_as_211_and_a_decimal_is_not_911(reply):
    assert _respond(_agent("emergent", reply))["response"] == f"{EMERGENT_OPENER} {reply}"
