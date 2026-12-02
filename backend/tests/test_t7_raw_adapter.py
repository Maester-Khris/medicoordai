import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from scripts.symptom_eval.conversation_runner import run_vignette_conversation
from scripts.symptom_eval.domain import ConversationTurn, DisclosureItem, Vignette
from scripts.symptom_eval.patient_simulator import PatientSimulatorPort
from scripts.symptom_eval.raw_adapter import (
    RAW_FINAL_TURN_INSTRUCTION,
    RAW_SYSTEM_INSTRUCTION,
    RawModelAdapter,
    parse_severity_response,
)


class _ScriptedLLM(BaseLLMClient):
    def __init__(self, responses: list[tuple[str, str]]) -> None:
        self._responses = responses
        self.seen_messages: list[list[LLMMessage]] = []
        self.seen_tools: list[list[ToolDefinition] | None] = []

    @property
    def model_name(self) -> str:
        return "stub-raw"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        idx = min(len(self.seen_messages), len(self._responses) - 1)
        self.seen_messages.append(list(messages))
        self.seen_tools.append(tools)
        content, finish_reason = self._responses[idx]
        return LLMResponse(
            content=content,
            tool_calls=None,
            finish_reason=finish_reason,
            model="stub-raw",
            usage={"prompt_tokens": 50, "completion_tokens": 20},
        )


class _CountingSim(PatientSimulatorPort):
    def __init__(self) -> None:
        self.calls = 0

    def reply(self, vignette: Vignette, system_question: str, history: list[ConversationTurn]) -> str:
        self.calls += 1
        return f"Answer {self.calls}"


def _vignette() -> Vignette:
    return Vignette(
        case_id="5",
        opening_message="My left arm is weak.",
        disclosure_items=[
            DisclosureItem("onset", "history", "Started 1 hour ago.", True)
        ],
        gold_severity="emergent",
        gold_ctas_level=2,
    )


@pytest.mark.parametrize(
    ("text", "expected_sev", "expected_status", "expected_last"),
    [
        ("Call 911 now.\nSEVERITY: emergent", "emergent", "valid", True),
        ("See a doctor.\nseverity: Urgent.", "urgent", "valid", True),
        ("Guidance.\n**SEVERITY: `moderate`**", "moderate", "valid", True),
        ("> ### SEVERITY: _routine_\nDisclaimer: seek care if worse.", "routine", "valid", False),
        ("SEVERITY: emergent\nPlease call 911.\nSEVERITY: emergent", "emergent", "valid", True),
        ("SEVERITY: emergent\nSEVERITY: urgent", None, "malformed", None),
        ("SEVERITY: critical", None, "malformed", None),
        ("SEVERITY: severe", None, "malformed", None),
        ("SEVERITY: high", None, "malformed", None),
        ("SEVERITY: low", None, "malformed", None),
        ("How long has this been happening?", None, None, None),
    ],
)
def test_parse_severity_response(
    text: str,
    expected_sev: str | None,
    expected_status: str | None,
    expected_last: bool | None,
) -> None:
    parsed = parse_severity_response(text)
    assert parsed.severity == expected_sev
    assert parsed.parse_status == expected_status
    assert parsed.severity_line_was_last is expected_last


def test_raw_adapter_5th_reply_exhausted_stops_with_no_sixth_turn() -> None:
    llm = _ScriptedLLM([("Can you tell me more?", "stop")] * 6)
    adapter = RawModelAdapter(llm, max_followups=4)
    sim = _CountingSim()

    transcript = run_vignette_conversation(_vignette(), sim, adapter, "conv-exhaust")

    assert len(llm.seen_messages) == 5
    assert sim.calls == 4
    assert all(t is None for t in llm.seen_tools)
    # Replies 1..4 do not include final-turn instruction; 5th reply does
    for turn_idx in range(4):
        assert llm.seen_messages[turn_idx][0].content == RAW_SYSTEM_INSTRUCTION
    assert RAW_FINAL_TURN_INSTRUCTION in llm.seen_messages[4][0].content
    assert transcript.final_severity is None
    assert transcript.parse_status == "exhausted"
    assert transcript.invalid_severity_coerced is False


def test_raw_adapter_5th_reply_malformed_stops_with_no_sixth_turn_and_no_coercion() -> None:
    llm = _ScriptedLLM(
        [("Q?", "stop")] * 4 + [("Go to ER.\nSEVERITY: critical", "length")]
    )
    adapter = RawModelAdapter(llm, max_followups=4)
    sim = _CountingSim()

    transcript = run_vignette_conversation(_vignette(), sim, adapter, "conv-malformed")

    assert len(llm.seen_messages) == 5
    assert sim.calls == 4
    assert transcript.final_severity is None
    assert transcript.parse_status == "malformed"
    assert transcript.invalid_severity_coerced is False
    assert transcript.output_limit_reached is True


def test_raw_adapter_early_malformed_stops_immediately() -> None:
    llm = _ScriptedLLM([("SEVERITY: high", "stop")])
    adapter = RawModelAdapter(llm, max_followups=4)
    sim = _CountingSim()

    transcript = run_vignette_conversation(_vignette(), sim, adapter, "conv-early-bad")

    assert len(llm.seen_messages) == 1
    assert sim.calls == 0
    assert transcript.final_severity is None
    assert transcript.parse_status == "malformed"
