"""T2 of the model-driven loop: under enforce the model gets one trailing system message with the state line each
turn after the first, rebuilt from the ledger and replaced, never accumulated. The prompt explains it and no longer
scripts the order of the questions."""
import asyncio

import pytest

from llm.base import BaseLLMClient, LLMResponse
from llm.fact_store import InMemoryFactStore
from llm.prompts import build_system_prompt
from services.llm_agent import LLMAgent
from services.triage_state import SCREEN_QUESTION

PATIENT_1 = "My child has been throwing up and has watery stools for three days."
PATIENT_2 = "It is for my child, who is 2. It is severe and she cannot keep anything down. None of those things."
SCREEN_TURN = f"{SCREEN_QUESTION} Also, please tell me who this is for, how long this has been going on, and how bad it is."
TURN_2 = [{"role": "user", "content": PATIENT_1}, {"role": "assistant", "content": SCREEN_TURN}]
LEDGER = [
    {"item_id": "u:screen", "status": "answered", "quote": "None of those things"},
    {"item_id": "b:who", "status": "answered", "quote": "for my child, who is 2"},
]
PREFIX = "Checklist state: "


class _Recorder(BaseLLMClient):
    def __init__(self) -> None:
        self.calls: list[list] = []

    @property
    def model_name(self) -> str:
        return "fake"

    async def chat(self, messages, tools=None, temperature=0.2, stop=None, force_tool=None) -> LLMResponse:
        self.calls.append(list(messages))
        return LLMResponse(content="How long has this been going on?", tool_calls=None, finish_reason="stop", model="fake", usage={})


def _state_messages(messages: list) -> list[str]:
    return [m.content for m in messages if m.role == "system" and m.content.startswith(PREFIX)]


def _go(client: _Recorder, store: InMemoryFactStore | None, history: list[dict] = TURN_2) -> dict:
    agent = LLMAgent(client=client, fact_store=store)
    return asyncio.run(agent.respond(PATIENT_2, history, conversation_id="c1"))


def _primed() -> InMemoryFactStore:
    store = InMemoryFactStore()
    asyncio.run(store.save("c1", LEDGER))
    return store


@pytest.fixture(autouse=True)
def _enforce(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", "enforce")


def test_the_last_message_is_the_state_line_built_from_the_ledger() -> None:
    client = _Recorder()
    _go(client, _primed())
    first = client.calls[0]
    assert first[-1].role == "system"
    assert first[-1].content == PREFIX + "done: u:screen b:who; open: b:duration b:severity m:probe; declined: -"


def test_without_a_ledger_everything_is_open_and_code_declines_are_not_shown() -> None:
    client = _Recorder()
    _go(client, None)
    assert _state_messages(client.calls[0]) == [PREFIX + "done: -; open: u:screen b:who b:duration b:severity m:probe; declined: -"]


def test_exactly_one_state_message_per_call_across_turns() -> None:
    client, store = _Recorder(), _primed()
    _go(client, store)
    _go(client, store, history=[*TURN_2, {"role": "user", "content": PATIENT_2}, {"role": "assistant", "content": "How long?"}])
    assert all(len(_state_messages(call)) == 1 for call in client.calls)


@pytest.mark.parametrize("mode", ["off", "shadow"])
def test_other_modes_never_send_the_state_line(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("TRIAGE_SUFFICIENCY", mode)
    client = _Recorder()
    _go(client, _primed())
    assert all(_state_messages(call) == [] for call in client.calls)


def test_the_prompt_explains_the_state_line_and_no_longer_scripts_the_order() -> None:
    prompt = build_system_prompt(sufficiency=True)
    assert "Checklist state" in prompt and "which open item" in prompt
    assert "once the screen and basics are covered" not in prompt
    assert "m:probe" in prompt and "one question" in prompt.lower()
