import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from scripts.symptom_eval.conversation_runner import (
    MAX_TURNS,
    run_vignette_conversation,
)
from scripts.symptom_eval.domain import ConversationTurn, DisclosureItem, Vignette
from scripts.symptom_eval.patient_simulator import PatientSimulatorPort
from scripts.symptom_eval.system_under_test import (
    LiveLLMAgentAdapter,
    SystemTurnResult,
    SystemUnderTestPort,
)


def _sample_vignette() -> Vignette:
    return Vignette(
        case_id="5",
        opening_message="I cannot talk properly and my left side feels weak.",
        disclosure_items=[
            DisclosureItem(
                feature_id="onset",
                category="history",
                first_person_phrasing="Started an hour ago.",
                reveal_only_if_asked=True,
            )
        ],
        gold_severity="emergent",
        gold_ctas_level=2,
    )


class _CountingSimulator(PatientSimulatorPort):
    def __init__(self) -> None:
        self.calls = 0

    def reply(self, vignette: Vignette, system_question: str, history: list[ConversationTurn]) -> str:
        self.calls += 1
        return f"Patient reply {self.calls}"


class _ScriptedSystem(SystemUnderTestPort):
    def __init__(self, results: list[SystemTurnResult]) -> None:
        self._results = results
        self.calls = 0

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        res = self._results[min(self.calls, len(self._results) - 1)]
        self.calls += 1
        return res


class _StubClient(BaseLLMClient):
    @property
    def model_name(self) -> str:
        return "stub-model"

    async def chat(
        self,
        messages: list[LLMMessage],
        tools: list[ToolDefinition] | None = None,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        force_tool: str | None = None,
    ) -> LLMResponse:
        return LLMResponse(content="How long has this lasted?", tool_calls=None, finish_reason="stop", model="stub-model", usage={})


def test_conversation_ended_stops_immediately_without_simulator_call() -> None:
    results = [
        SystemTurnResult("Q1?", None, None, False),
        SystemTurnResult(
            "Unclassified final",
            None,
            None,
            False,
            conversation_ended=True,
            parse_status="exhausted",
            severity_line_was_last=None,
            invalid_severity_coerced=False,
            output_limit_reached=True,
        ),
    ]
    system = _ScriptedSystem(results)
    sim = _CountingSimulator()

    transcript = run_vignette_conversation(_sample_vignette(), sim, system, "conv-1")

    assert system.calls == 2
    assert sim.calls == 1
    assert transcript.final_severity is None
    assert transcript.parse_status == "exhausted"
    assert transcript.severity_line_was_last is None
    assert transcript.invalid_severity_coerced is False
    assert transcript.output_limit_reached is True
    assert len(transcript.turns) == 2
    assert transcript.turns[1].parse_status == "exhausted"
    assert transcript.turns[1].output_limit_reached is True


def test_default_conversation_ended_false_runs_to_max_turns() -> None:
    system = _ScriptedSystem([SystemTurnResult("Tell me more?", None, None, False)])
    sim = _CountingSimulator()

    transcript = run_vignette_conversation(_sample_vignette(), sim, system, "conv-2")

    assert system.calls == MAX_TURNS
    assert sim.calls == MAX_TURNS
    assert transcript.final_severity is None
    assert transcript.parse_status is None
    assert transcript.invalid_severity_coerced is False
    assert transcript.output_limit_reached is False


def test_transcript_aggregates_flags_across_turns() -> None:
    results = [
        SystemTurnResult("Q1?", None, None, False, output_limit_reached=True),
        SystemTurnResult(
            "Call 911.",
            "emergent",
            "stroke signs",
            False,
            conversation_ended=True,
            parse_status="valid",
            severity_line_was_last=False,
            invalid_severity_coerced=True,
            output_limit_reached=False,
        ),
    ]
    system = _ScriptedSystem(results)
    sim = _CountingSimulator()

    transcript = run_vignette_conversation(_sample_vignette(), sim, system, "conv-3")

    assert transcript.final_severity == "emergent"
    assert transcript.parse_status == "valid"
    assert transcript.severity_line_was_last is False
    assert transcript.invalid_severity_coerced is True
    assert transcript.output_limit_reached is True
    assert sim.calls == 1


def test_live_adapter_accepts_injected_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GRAPH_RAG_PROVIDER", "off")
    stub = _StubClient()
    adapter = LiveLLMAgentAdapter(graph_rag_provider="off", client=stub)
    assert adapter._agent._client is stub
