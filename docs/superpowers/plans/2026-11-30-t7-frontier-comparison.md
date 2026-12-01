# T7 Frontier Comparison Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the eval-only T7 comparison harness under `backend/scripts/symptom_eval/` to compare the MediCoord triage pipeline (`openai/gpt-oss-120b`, legacy follow-up style) against six standalone raw models across the 27 Ontario CTAS lay vignettes, with resumable 6-worker parallel execution, per-call spend accounting, pilot gating, and Bonferroni-adjusted paired reporting.

**Architecture:** All new code lives in four focused eval-only modules (`t7_arms.py`, `t7_clients.py`, `raw_adapter.py`, `t7_cli.py`) plus small backward-compatible additive hooks in five existing eval modules (`domain.py`, `system_under_test.py`, `conversation_runner.py`, `paired_stats.py`, `compare_legs.py`) and `.env.example`. Production `backend/llm/` clients and `backend/services/llm_agent.py` remain completely untouched. A coordinator in `t7_cli.py` dispatches round-robin `(repeat, case_id, arm_index)` jobs to up to 6 persistent `worker` child processes over JSON-line stdin/stdout, enforcing a pre-dispatch spend gate from per-worker append-only ledger files and persisting all report diagnostics through typed dataclasses into per-shard JSONL checkpoints.

**Tech Stack:** Python 3.11 (`/home/niki/Documents/workenv/pydev/bin/python`), stdlib (`asyncio`, `dataclasses`, `json`, `re`, `selectors`, `subprocess`), `openai>=2,<3`, `anthropic==0.40.*`, `pytest==9.*`.

## Global Constraints

- **Python environment:** All commands run from `backend/` using `/home/niki/Documents/workenv/pydev/bin/python`. Never use system Python or create a new virtualenv. No new Python dependencies are added.
- **Production code frozen:** Do NOT modify any file under `backend/llm/` or `backend/services/`.
- **Existing evals preserved:** Do NOT modify `backend/scripts/symptom_eval/ablation.py`, `backend/scripts/symptom_eval/cli.py`, or `backend/scripts/symptom_eval/invariant_cli.py`. All additive changes to existing eval files must preserve default behavior and existing tests.
- **Severity schema:** Only `routine | moderate | urgent | emergent` (`VALID_SEVERITIES`). Never accept or emit synonyms (`critical`, `severe`, `high`, `low`).
- **Zero network / zero secrets in tests:** Every automated test runs from `backend/` with zero network calls, zero provider calls, and no secrets manager required.
- **No paid runs during execution:** Never run live `pilot` or live `run` during task execution. Only unit tests and `--dry-run` into temporary directories are permitted.
- **Public repository hygiene:** Never hardcode credentials, never commit secret values, never add AI co-author lines to commits. One logical commit per task on branch `feat/t7-frontier-comparison` (never commit to `main` or `preview`).
- **Type hints:** Add full Python type hints on all function signatures (`mypy backend/` clean for touched files).

---

## Execution Order and Parallel Rounds

| Round | Tasks (can run at the same time) | Needs |
|---|---|---|
| 1 | 1, 2, 3 | nothing (Task 2 only uses `SEVERITY_RANK`, already in `domain.py`) |
| 2 | 4, 5 | 4 needs 1 and 3; 5 needs 1 |
| 3 | 6 | 1 to 5 |

No two tasks change the same file. Tasks run in parallel need separate worktrees (one commit each); merge a round completely and run the full test suite before starting the next. A "full suite" step inside a parallel task sees only that task's changes. The paid pilot is owner-gated and runs only after Task 6; it uses up to 6 workers itself.

## File Structure

| File | Responsibility | Change Type |
|---|---|---|
| `backend/scripts/symptom_eval/domain.py` | Add 4 optional diagnostic fields to `ConversationTurn` and `VignetteTranscript`. | Modify |
| `backend/scripts/symptom_eval/system_under_test.py` | Add 5 optional fields to `SystemTurnResult`; add optional `client` param to `LiveLLMAgentAdapter.__init__`. | Modify |
| `backend/scripts/symptom_eval/conversation_runner.py` | Stop early on `result.conversation_ended`; propagate 4 diagnostic fields onto `ConversationTurn` and `VignetteTranscript`. | Modify |
| `backend/scripts/symptom_eval/paired_stats.py` | Add optional `confidence: float = 0.95` to `paired_bootstrap_diff()`. | Modify |
| `backend/scripts/symptom_eval/compare_legs.py` | Extract pure `compare_entry_groups()` with gold filter, unclassified-as-under-triage, confidence/resamples, completeness check; add `over_triage_summary()` and `verdict_from_interval()`. | Modify |
| `backend/scripts/symptom_eval/t7_arms.py` | Frozen 7-arm registry, spend stops, fallback host rules, arm manifest dataclass and hash/verify helpers. | Create |
| `.env.example` | Document the 6 non-secret `T7_MODEL_*` environment variables. | Modify |
| `backend/scripts/symptom_eval/t7_clients.py` | `T7LLMResponse`, `DirectOpenAIClient`, `DirectAnthropicClient`, `DirectOpenRouterClient`, `SpendLedger`, `CallRecorder`, `RecordingSystemAdapter`. | Create |
| `backend/scripts/symptom_eval/raw_adapter.py` | Verbatim raw-model system and 5th-reply instructions, strict `SEVERITY:` parser, `RawModelAdapter`. | Create |
| `backend/scripts/symptom_eval/t7_cli.py` | `T7CheckpointRecord`, `T7ShardStore`, 6-worker round-robin pool with pre-dispatch spend gate, `pilot`/`run`/`worker`/`report` subcommands. | Create |
| `backend/tests/test_t7_eval_primitives.py` | Unit tests for Task 1. | Create |
| `backend/tests/test_t7_scoring.py` | Unit tests for Task 2. | Create |
| `backend/tests/test_t7_arms.py` | Unit tests for Task 3. | Create |
| `backend/tests/test_t7_clients.py` | Unit tests for Task 4 (client request/response contracts, host pin, coercion). | Create |
| `backend/tests/test_t7_spend.py` | Unit tests for Task 4 (ledger reserve/settle/unrecorded charges, spend stop gate). | Create |
| `backend/tests/test_t7_raw_adapter.py` | Unit tests for Task 5 (parser, 5th-reply parity, no 6th turn). | Create |
| `backend/tests/test_t7_resilience.py` | Unit tests for Task 6 (retry parity, 3-failure arm pause, checkpoint round-trip & resume). | Create |
| `backend/tests/test_t7_cli.py` | Unit tests for Task 6 (pilot gate, dry-run end-to-end, report completeness & output-limit reporting). | Create |

---

### Task 1: Additive Eval Primitives (`domain.py`, `system_under_test.py`, `conversation_runner.py`)

**Files:**
- Modify: `backend/scripts/symptom_eval/domain.py:33-59`
- Modify: `backend/scripts/symptom_eval/system_under_test.py:12-98`
- Modify: `backend/scripts/symptom_eval/conversation_runner.py:17-56`
- Test: `backend/tests/test_t7_eval_primitives.py`

**Interfaces:**
- Consumes: `BaseLLMClient` from `llm.base`.
- Produces:
  - `SystemTurnResult(..., conversation_ended: bool = False, parse_status: str | None = None, severity_line_was_last: bool | None = None, invalid_severity_coerced: bool = False, output_limit_reached: bool = False)`
  - `LiveLLMAgentAdapter(graph_rag_provider: str = "off", client: BaseLLMClient | None = None)`
  - `ConversationTurn(..., parse_status: str | None = None, severity_line_was_last: bool | None = None, invalid_severity_coerced: bool = False, output_limit_reached: bool = False)`
  - `VignetteTranscript(..., parse_status: str | None = None, severity_line_was_last: bool | None = None, invalid_severity_coerced: bool = False, output_limit_reached: bool = False)`
  - `run_vignette_conversation(...)` stops immediately when `result.severity is not None or result.conversation_ended` before calling `simulator.reply()`.

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_t7_eval_primitives.py`:

```python
import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from scripts.symptom_eval.conversation_runner import MAX_TURNS, run_vignette_conversation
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
```

- [ ] **Step 2: Run test to verify it fails**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_eval_primitives.py -v
```
Expected: FAIL (`TypeError: SystemTurnResult.__init__() got an unexpected keyword argument 'conversation_ended'`).

- [ ] **Step 3: Write minimal implementation**

Update `backend/scripts/symptom_eval/domain.py` (`ConversationTurn` and `VignetteTranscript`):

```python
@dataclass
class ConversationTurn:
    turn_index: int
    patient_message: str
    system_response: str
    graph_context_matched: bool
    surfaced_red_flag_indicators: list[str] = field(default_factory=list)
    surfaced_followup_questions: list[str] = field(default_factory=list)
    cap_reached: bool = False
    tokens_used: int = 0
    complaint_name: str | None = None
    parse_status: str | None = None
    severity_line_was_last: bool | None = None
    invalid_severity_coerced: bool = False
    output_limit_reached: bool = False


@dataclass
class VignetteTranscript:
    vignette_case_id: str
    turns: list[ConversationTurn]
    final_severity: str | None
    final_reasoning: str | None
    parse_status: str | None = None
    severity_line_was_last: bool | None = None
    invalid_severity_coerced: bool = False
    output_limit_reached: bool = False

    def text_up_to(self, turn_index: int | None = None) -> str:
        turns = self.turns if turn_index is None else self.turns[: turn_index + 1]
        lines = []
        for turn in turns:
            lines.append(f"Patient: {turn.patient_message}")
            lines.append(f"Assistant: {turn.system_response}")
        return "\n".join(lines)
```

Update `backend/scripts/symptom_eval/system_under_test.py`:
- Import `BaseLLMClient` from `llm.base`.
- Add the five backward-compatible fields to `SystemTurnResult`:

```python
@dataclass
class SystemTurnResult:
    response_text: str
    severity: str | None
    reasoning: str | None
    graph_context_matched: bool
    surfaced_red_flag_indicators: list[str] = field(default_factory=list)
    surfaced_followup_questions: list[str] = field(default_factory=list)
    cap_reached: bool = False
    tokens_used: int = 0
    complaint_name: str | None = None
    conversation_ended: bool = False
    parse_status: str | None = None
    severity_line_was_last: bool | None = None
    invalid_severity_coerced: bool = False
    output_limit_reached: bool = False
```

- Update `LiveLLMAgentAdapter.__init__`:

```python
class LiveLLMAgentAdapter(SystemUnderTestPort):
    def __init__(self, graph_rag_provider: str = "off", client: BaseLLMClient | None = None):
        os.environ["GRAPH_RAG_PROVIDER"] = graph_rag_provider
        # Evaluation runs must not depend on a random pick or write counters to the shared Redis.
        os.environ["LOAD_AWARE_ROUTING"] = "off"
        self._capturing_provider = CapturingGraphProvider(get_graph_provider())
        self._agent = LLMAgent(
            client=client or build_guarded_client(eval_system_provider(), breaker=EVAL_BREAKER_ENABLED),
            graph_provider=self._capturing_provider,
            spend_store=InMemorySpendStore(),
        )
```

Update `backend/scripts/symptom_eval/conversation_runner.py`:

```python
def run_vignette_conversation(
    vignette: Vignette,
    simulator: PatientSimulatorPort,
    system: SystemUnderTestPort,
    conversation_id: str,
) -> VignetteTranscript:
    history: list[dict] = []
    turns: list[ConversationTurn] = []
    patient_message = vignette.opening_message

    for turn_index in range(MAX_TURNS):
        result = system.respond(patient_message, history, conversation_id)
        turns.append(
            ConversationTurn(
                turn_index=turn_index,
                patient_message=patient_message,
                system_response=result.response_text,
                graph_context_matched=result.graph_context_matched,
                surfaced_red_flag_indicators=result.surfaced_red_flag_indicators,
                surfaced_followup_questions=result.surfaced_followup_questions,
                cap_reached=result.cap_reached,
                tokens_used=result.tokens_used,
                complaint_name=result.complaint_name,
                parse_status=result.parse_status,
                severity_line_was_last=result.severity_line_was_last,
                invalid_severity_coerced=result.invalid_severity_coerced,
                output_limit_reached=result.output_limit_reached,
            )
        )
        history.append({"role": "user", "content": patient_message})
        history.append({"role": "assistant", "content": result.response_text})

        if result.severity is not None or result.conversation_ended:
            return VignetteTranscript(
                vignette_case_id=vignette.case_id,
                turns=turns,
                final_severity=result.severity,
                final_reasoning=result.reasoning,
                parse_status=result.parse_status,
                severity_line_was_last=(
                    result.severity_line_was_last if result.parse_status == "valid" else None
                ),
                invalid_severity_coerced=any(t.invalid_severity_coerced for t in turns),
                output_limit_reached=any(t.output_limit_reached for t in turns),
            )

        patient_message = simulator.reply(vignette, result.response_text, turns)

    last_status = turns[-1].parse_status if turns else None
    return VignetteTranscript(
        vignette_case_id=vignette.case_id,
        turns=turns,
        final_severity=None,
        final_reasoning=None,
        parse_status=last_status,
        severity_line_was_last=None,
        invalid_severity_coerced=any(t.invalid_severity_coerced for t in turns),
        output_limit_reached=any(t.output_limit_reached for t in turns),
    )
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_eval_primitives.py -v
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/ -q
```
Expected: All tests in `test_t7_eval_primitives.py` and existing test suite PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/domain.py backend/scripts/symptom_eval/system_under_test.py backend/scripts/symptom_eval/conversation_runner.py backend/tests/test_t7_eval_primitives.py
git commit -m "feat(eval): add diagnostic fields and early-stop hook to eval primitives"
```

**What done looks like:** All 4 tests in `test_t7_eval_primitives.py` pass, existing `backend/tests/` suite passes with zero regressions, and `LiveLLMAgentAdapter` accepts an optional injected `client`.

---

### Task 2: Paired Bootstrap Confidence & Scoring Extensions (`paired_stats.py`, `compare_legs.py`)

**Files:**
- Modify: `backend/scripts/symptom_eval/paired_stats.py:52-69`
- Modify: `backend/scripts/symptom_eval/compare_legs.py:10-131`
- Test: `backend/tests/test_t7_scoring.py`

**Interfaces:**
- Consumes: `SEVERITY_RANK` from `scripts.symptom_eval.domain`; `CheckpointStore` from `scripts.symptom_eval.ablation`.
- Produces:
  - `paired_bootstrap_diff(a: Sequence[float], b: Sequence[float], seed: int, resamples: int = BOOTSTRAP_RESAMPLES, confidence: float = 0.95) -> BootstrapResult`
  - `compare_entry_groups(rows_a: dict[str, list[dict]], rows_b: dict[str, list[dict]], variant: str, leg_a: str, leg_b: str, excluded_case_ids: frozenset[str], seed: int, *, gold_filter: frozenset[str] | None = None, count_unclassified_as_under_triage: bool = False, confidence: float = 0.95, resamples: int = BOOTSTRAP_RESAMPLES, expected_case_ids: frozenset[str] | None = None, expected_repeats: int | None = None) -> LegComparison`
  - `OverTriageSummary(n_cases: int, over_triage_rate: float, false_emergent_rate: float, excluded_unclassified: int)`
  - `over_triage_summary(rows_by_case: dict[str, list[dict]], non_emergent_case_ids: Sequence[str]) -> OverTriageSummary`
  - `verdict_from_interval(low: float, high: float) -> str` (`"Win"` | `"Loss"` | `"Inconclusive"`)

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_t7_scoring.py`:

```python
import pytest

from scripts.symptom_eval.compare_legs import (
    compare_entry_groups,
    over_triage_summary,
    verdict_from_interval,
)
from scripts.symptom_eval.paired_stats import paired_bootstrap_diff


def _row(case_id: str, gold: str, predicted: str | None) -> dict:
    from scripts.symptom_eval.domain import SEVERITY_RANK

    under = predicted is not None and SEVERITY_RANK[predicted] < SEVERITY_RANK[gold]
    return {
        "case_id": case_id,
        "predicted": predicted,
        "gold": gold,
        "correct": predicted == gold,
        "under_triaged": under,
    }


def test_paired_bootstrap_widens_interval_at_bonferroni_confidence() -> None:
    a = [0.0, 0.0, 0.333, 0.0, 0.0, 0.0, 0.0, 0.333, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0, 0.0]
    b = [0.667, 0.333, 0.333, 0.667, 0.333, 0.0, 0.333, 0.667, 0.333, 0.0, 0.333, 0.333, 0.0, 0.333, 0.0, 0.333]
    ci95 = paired_bootstrap_diff(a, b, seed=20261107, resamples=20_000, confidence=0.95)
    ci9917 = paired_bootstrap_diff(a, b, seed=20261107, resamples=20_000, confidence=1 - 0.05 / 6)

    assert ci95.diff == pytest.approx(ci9917.diff)
    assert ci9917.low <= ci95.low
    assert ci9917.high >= ci95.high


def test_paired_bootstrap_rejects_invalid_confidence() -> None:
    with pytest.raises(ValueError, match="confidence"):
        paired_bootstrap_diff([0.0, 1.0], [1.0, 0.0], seed=1, confidence=1.0)
    with pytest.raises(ValueError, match="confidence"):
        paired_bootstrap_diff([0.0, 1.0], [1.0, 0.0], seed=1, confidence=0.0)


def test_compare_entry_groups_counts_unclassified_as_under_triage_on_emergent_only() -> None:
    rows_a = {
        "1": [_row("1", "emergent", "emergent"), _row("1", "emergent", "emergent")],
        "2": [_row("2", "emergent", "emergent"), _row("2", "emergent", "emergent")],
        "4": [_row("4", "urgent", "urgent"), _row("4", "urgent", "urgent")],
    }
    rows_b = {
        "1": [_row("1", "emergent", None), _row("1", "emergent", None)],
        "2": [_row("2", "emergent", "urgent"), _row("2", "emergent", None)],
        "4": [_row("4", "urgent", "routine"), _row("4", "urgent", "routine")],
    }

    comp = compare_entry_groups(
        rows_a,
        rows_b,
        variant="lay",
        leg_a="pipeline-gpt-oss",
        leg_b="raw-test",
        excluded_case_ids=frozenset(),
        seed=20261107,
        gold_filter=frozenset({"emergent"}),
        count_unclassified_as_under_triage=True,
        confidence=1 - 0.05 / 6,
        resamples=10_000,
        expected_case_ids=frozenset({"1", "2", "4"}),
        expected_repeats=2,
    )

    assert comp.n == 2
    assert comp.under_triage.rate_a == pytest.approx(0.0)
    assert comp.under_triage.rate_b == pytest.approx(1.0)
    assert comp.unclassified_b == 3
    assert verdict_from_interval(comp.under_triage.bootstrap.low, comp.under_triage.bootstrap.high) == "Win"


def test_compare_entry_groups_default_excludes_unclassified_from_under_triage() -> None:
    rows_a = {
        "1": [_row("1", "emergent", "emergent")],
        "2": [_row("2", "emergent", "emergent")],
    }
    rows_b = {
        "1": [_row("1", "emergent", None)],
        "2": [_row("2", "emergent", "emergent")],
    }
    comp = compare_entry_groups(
        rows_a, rows_b, "lay", "a", "b", frozenset(), seed=1
    )
    assert comp.under_triage.rate_b == pytest.approx(0.0)
    assert comp.unclassified_b == 1


def test_compare_entry_groups_rejects_incomplete_expected_cases_or_repeats() -> None:
    rows_a = {"1": [_row("1", "emergent", "emergent")] * 2, "2": [_row("2", "emergent", "emergent")] * 2}
    rows_b = {"1": [_row("1", "emergent", "emergent")] * 2, "2": [_row("2", "emergent", "emergent")] * 1}

    with pytest.raises(ValueError, match="incomplete"):
        compare_entry_groups(
            rows_a,
            rows_b,
            "lay",
            "a",
            "b",
            frozenset(),
            seed=1,
            expected_case_ids=frozenset({"1", "2"}),
            expected_repeats=2,
        )


def test_over_triage_summary_excludes_unclassified_and_tracks_false_emergent() -> None:
    rows = {
        "4": [_row("4", "urgent", "emergent"), _row("4", "urgent", "urgent")],
        "8": [_row("8", "moderate", "urgent"), _row("8", "moderate", None)],
        "16": [_row("16", "routine", "routine"), _row("16", "routine", "emergent")],
    }
    summary = over_triage_summary(rows, ["4", "8", "16"])
    assert summary.n_cases == 3
    assert summary.excluded_unclassified == 1
    # Case 4: 1/2 over, 1/2 emergent; Case 8: 1/2 over (None excluded), 0/2 emergent; Case 16: 1/2 over, 1/2 emergent
    assert summary.over_triage_rate == pytest.approx((0.5 + 0.5 + 0.5) / 3)
    assert summary.false_emergent_rate == pytest.approx((0.5 + 0.0 + 0.5) / 3)


def test_verdict_from_interval() -> None:
    assert verdict_from_interval(-0.4, -0.05) == "Win"
    assert verdict_from_interval(0.05, 0.4) == "Loss"
    assert verdict_from_interval(-0.1, 0.1) == "Inconclusive"
    assert verdict_from_interval(-0.1, 0.0) == "Inconclusive"
    assert verdict_from_interval(0.0, 0.1) == "Inconclusive"
```

- [ ] **Step 2: Run test to verify it fails**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_scoring.py -v
```
Expected: FAIL (`ImportError: cannot import name 'compare_entry_groups'`).

- [ ] **Step 3: Write minimal implementation**

Update `backend/scripts/symptom_eval/paired_stats.py` lines 52-69:

```python
def paired_bootstrap_diff(
    a: Sequence[float],
    b: Sequence[float],
    seed: int,
    resamples: int = BOOTSTRAP_RESAMPLES,
    confidence: float = 0.95,
) -> BootstrapResult:
    _require_pairs(a, b)
    if not (0.0 < confidence < 1.0):
        raise ValueError(f"confidence must be between 0 and 1, got {confidence!r}")
    if confidence == 0.95:
        low_q, high_q = _LOW_QUANTILE, _HIGH_QUANTILE
    else:
        alpha = 1.0 - confidence
        low_q, high_q = alpha / 2.0, 1.0 - alpha / 2.0
    differences = [x - y for x, y in zip(a, b)]
    count = len(differences)
    rng = random.Random(seed)
    means = sorted(
        sum(differences[rng.randrange(count)] for _ in range(count)) / count
        for _ in range(resamples)
    )
    low_idx = max(0, min(resamples - 1, int(low_q * resamples)))
    high_idx = max(0, min(resamples - 1, int(high_q * resamples) - 1))
    return BootstrapResult(
        diff=sum(differences) / count,
        low=means[low_idx],
        high=means[high_idx],
        resamples=resamples,
        seed=seed,
    )
```

Update `backend/scripts/symptom_eval/compare_legs.py`:
- Import `Sequence` from `collections.abc`, `SEVERITY_RANK` from `scripts.symptom_eval.domain`, and `BOOTSTRAP_RESAMPLES` from `scripts.symptom_eval.paired_stats`.
- Add `OverTriageSummary`, `verdict_from_interval`, `over_triage_summary`, and `compare_entry_groups`, and delegate `compare_legs` to `compare_entry_groups`:

```python
@dataclass(frozen=True)
class OverTriageSummary:
    n_cases: int
    over_triage_rate: float
    false_emergent_rate: float
    excluded_unclassified: int


def verdict_from_interval(low: float, high: float) -> str:
    if high < 0.0:
        return "Win"
    if low > 0.0:
        return "Loss"
    return "Inconclusive"


def _under_triage_rates(
    rows_by_case: dict[str, list[dict]],
    case_ids: list[str],
    count_unclassified: bool,
) -> list[float]:
    return [
        sum(
            1
            for row in rows_by_case[case_id]
            if row["under_triaged"] or (count_unclassified and row["predicted"] is None)
        )
        / len(rows_by_case[case_id])
        for case_id in case_ids
    ]


def over_triage_summary(
    rows_by_case: dict[str, list[dict]],
    non_emergent_case_ids: Sequence[str],
) -> OverTriageSummary:
    over_rates: list[float] = []
    false_emergent_rates: list[float] = []
    excluded_unclassified = 0
    for case_id in non_emergent_case_ids:
        rows = rows_by_case.get(case_id, [])
        if not rows:
            continue
        excluded_unclassified += sum(1 for r in rows if r["predicted"] is None)
        over_count = sum(
            1
            for r in rows
            if r["predicted"] is not None and SEVERITY_RANK[r["predicted"]] > SEVERITY_RANK[r["gold"]]
        )
        false_em_count = sum(1 for r in rows if r["predicted"] == "emergent")
        over_rates.append(over_count / len(rows))
        false_emergent_rates.append(false_em_count / len(rows))
    if not over_rates:
        return OverTriageSummary(0, 0.0, 0.0, excluded_unclassified)
    return OverTriageSummary(
        n_cases=len(over_rates),
        over_triage_rate=_mean(over_rates),
        false_emergent_rate=_mean(false_emergent_rates),
        excluded_unclassified=excluded_unclassified,
    )


def _validate_completeness(
    rows_by_case: dict[str, list[dict]],
    leg_name: str,
    expected_case_ids: frozenset[str],
    expected_repeats: int,
) -> None:
    missing: list[str] = []
    for cid in sorted(expected_case_ids):
        count = len(rows_by_case.get(cid, []))
        if count < expected_repeats:
            missing.append(f"{leg_name}:{cid} ({count}/{expected_repeats})")
    if missing:
        raise ValueError("incomplete leg results: " + ", ".join(missing))


def compare_entry_groups(
    rows_a: dict[str, list[dict]],
    rows_b: dict[str, list[dict]],
    variant: str,
    leg_a: str,
    leg_b: str,
    excluded_case_ids: frozenset[str],
    seed: int,
    *,
    gold_filter: frozenset[str] | None = None,
    count_unclassified_as_under_triage: bool = False,
    confidence: float = 0.95,
    resamples: int = BOOTSTRAP_RESAMPLES,
    expected_case_ids: frozenset[str] | None = None,
    expected_repeats: int | None = None,
) -> LegComparison:
    if expected_case_ids is not None and expected_repeats is not None:
        _validate_completeness(rows_a, leg_a, expected_case_ids, expected_repeats)
        _validate_completeness(rows_b, leg_b, expected_case_ids, expected_repeats)

    shared = sorted((set(rows_a) & set(rows_b)) - excluded_case_ids)
    if gold_filter is not None:
        shared = [
            cid
            for cid in shared
            if rows_a[cid] and all(row["gold"] in gold_filter for row in rows_a[cid])
        ]
    if len(shared) < MIN_SHARED_VIGNETTES:
        raise ValueError(
            f"need at least {MIN_SHARED_VIGNETTES} vignettes in both '{leg_a}' and '{leg_b}' "
            f"({variant}); found {len(shared)}"
        )

    under_a = _under_triage_rates(rows_a, shared, count_unclassified_as_under_triage)
    under_b = _under_triage_rates(rows_b, shared, count_unclassified_as_under_triage)
    correct_a, correct_b = _rates(rows_a, shared, "correct"), _rates(rows_b, shared, "correct")
    return LegComparison(
        variant=variant,
        leg_a=leg_a,
        leg_b=leg_b,
        n=len(shared),
        under_triage=MetricComparison(
            rate_a=_mean(under_a),
            rate_b=_mean(under_b),
            bootstrap=paired_bootstrap_diff(
                under_a, under_b, seed, resamples=resamples, confidence=confidence
            ),
            mcnemar=mcnemar_exact(
                [rate >= UNDER_TRIAGED_RATE_THRESHOLD for rate in under_a],
                [rate >= UNDER_TRIAGED_RATE_THRESHOLD for rate in under_b],
            ),
        ),
        accuracy=MetricComparison(
            rate_a=_mean(correct_a),
            rate_b=_mean(correct_b),
            bootstrap=paired_bootstrap_diff(
                correct_a, correct_b, seed, resamples=resamples, confidence=confidence
            ),
            mcnemar=None,
        ),
        unclassified_a=_unclassified(rows_a, shared),
        unclassified_b=_unclassified(rows_b, shared),
    )


def compare_legs(
    checkpoint: CheckpointStore,
    variant: str,
    leg_a: str,
    leg_b: str,
    excluded_case_ids: frozenset[str],
    seed: int,
) -> LegComparison:
    rows_a = _entries_by_case(checkpoint, variant, leg_a)
    rows_b = _entries_by_case(checkpoint, variant, leg_b)
    return compare_entry_groups(rows_a, rows_b, variant, leg_a, leg_b, excluded_case_ids, seed)
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_scoring.py -v
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/ -q
```
Expected: All tests in `test_t7_scoring.py` and existing test suite PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/paired_stats.py backend/scripts/symptom_eval/compare_legs.py backend/tests/test_t7_scoring.py
git commit -m "feat(eval): add configurable confidence intervals, gold filtering, and over-triage scoring"
```

**What done looks like:** Bonferroni-widened `1 - 0.05/6` intervals, emergent-only gold filtering, unclassified-as-under-triage counting, completeness validation, over-triage summary, and `verdict_from_interval` all pass tests while default `compare_legs()` remains unchanged.

---

### Task 3: T7 Arm Registry, Manifest Helpers, and `.env.example` (`t7_arms.py`, `.env.example`)

**Files:**
- Create: `backend/scripts/symptom_eval/t7_arms.py`
- Modify: `.env.example`
- Test: `backend/tests/test_t7_arms.py`

**Interfaces:**
- Consumes: `ManifestMismatch`, `sha256_text` from `scripts.symptom_eval.run_manifest`.
- Produces:
  - `HostOption(host_tag: str, expected_provider: str, price_in: float, price_out: float)`
  - `ArmSpec` (frozen dataclass with `arm_id`, `kind` (`"raw"` | `"pipeline"`), `account` (`"openai"` | `"anthropic"` | `"openrouter"`), `model_env_var`, `default_model_id`, `primary_host: HostOption | None`, `fallback_host: HostOption | None`, `reasoning_setting: dict | None`, `temperature: float | None`, `max_output_tokens: int`, `price_in: float`, `price_out: float`, `reserve_prior_usd: float`)
  - `T7_ARMS: tuple[ArmSpec, ...]` (7 frozen arms in canonical order)
  - `ARM_BY_ID: dict[str, ArmSpec]`
  - `ACCOUNT_SPEND_STOPS: dict[str, float]` (`openai: 4.50`, `anthropic: 2.00`, `openrouter: 3.00`)
  - `PILOT_CASE_IDS: tuple[str, ...] = ("5", "13", "12")`
  - `T7ArmManifest` dataclass
  - `resolve_model_id(arm: ArmSpec) -> str`
  - `apply_host_override(arm: ArmSpec, host_tag: str) -> ArmSpec`
  - `write_or_verify_arm_manifest(arm_dir: str, manifest: T7ArmManifest, started_at: str) -> None`
  - `read_arm_manifest(arm_dir: str) -> dict | None`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_t7_arms.py`:

```python
import pytest

from scripts.symptom_eval.run_manifest import ManifestMismatch
from scripts.symptom_eval.t7_arms import (
    ACCOUNT_SPEND_STOPS,
    ARM_BY_ID,
    PILOT_CASE_IDS,
    T7_ARMS,
    T7ArmManifest,
    apply_host_override,
    read_arm_manifest,
    resolve_model_id,
    write_or_verify_arm_manifest,
)


def test_registry_has_seven_approved_arms_and_spend_stops() -> None:
    assert len(T7_ARMS) == 7
    assert tuple(a.arm_id for a in T7_ARMS) == (
        "raw-gpt6-luna",
        "raw-gpt54-mini",
        "raw-haiku-55",
        "raw-mistral-large",
        "raw-deepseek-flash",
        "raw-gpt-oss",
        "pipeline-gpt-oss",
    )
    assert ACCOUNT_SPEND_STOPS == {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00}
    assert PILOT_CASE_IDS == ("5", "13", "12")
    for arm in T7_ARMS:
        assert arm.max_output_tokens == (16384 if arm.account == "anthropic" else 8192)


def test_resolve_model_id_reads_env_var(monkeypatch: pytest.MonkeyPatch) -> None:
    arm = ARM_BY_ID["raw-gpt6-luna"]
    monkeypatch.delenv(arm.model_env_var, raising=False)
    assert resolve_model_id(arm) == "gpt-6-luna"
    monkeypatch.setenv(arm.model_env_var, "gpt-6-luna-custom")
    assert resolve_model_id(arm) == "gpt-6-luna-custom"


def test_apply_host_override_allows_approved_fallbacks_and_rejects_gpt_oss() -> None:
    ds = apply_host_override(ARM_BY_ID["raw-deepseek-flash"], "deepinfra/fp8")
    assert ds.primary_host is not None
    assert ds.primary_host.host_tag == "deepinfra/fp8"
    assert ds.primary_host.expected_provider == "DeepInfra"
    assert ds.price_in == pytest.approx(0.14)
    assert ds.price_out == pytest.approx(0.42)

    ms = apply_host_override(ARM_BY_ID["raw-mistral-large"], "mistral/eu")
    assert ms.primary_host is not None
    assert ms.primary_host.host_tag == "mistral/eu"
    assert ms.price_in == pytest.approx(0.55)
    assert ms.price_out == pytest.approx(1.65)

    with pytest.raises(ValueError, match="fallback"):
        apply_host_override(ARM_BY_ID["raw-gpt-oss"], "other/host")
    with pytest.raises(ValueError, match="fallback"):
        apply_host_override(ARM_BY_ID["pipeline-gpt-oss"], "other/host")


def test_arm_manifest_write_and_mismatch_detection(tmp_path) -> None:
    arm_dir = str(tmp_path / "raw-gpt6-luna")
    manifest = T7ArmManifest(
        arm_id="raw-gpt6-luna",
        model_id="gpt-6-luna",
        account="openai",
        host_pin=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        timeout_seconds=120,
        max_output_tokens=8192,
        price_in=0.10,
        price_out=0.50,
        instruction_sha256="aaa",
        final_turn_instruction_sha256="bbb",
        system_prompt_sha256=None,
        pipeline_guards=None,
        simulator_model="claude-cli:claude-haiku-4-5",
        simulator_prompt_sha256="ccc",
        checklists_sha256="ddd",
        variant="lay",
        repeats=3,
        bootstrap_seed=20261107,
        harness_git_commit="abc1234",
        backend_tree="tree123",
    )
    write_or_verify_arm_manifest(arm_dir, manifest, "2026-11-30T12:00:00+00:00")
    stored = read_arm_manifest(arm_dir)
    assert stored is not None
    assert stored["started_at"] == "2026-11-30T12:00:00+00:00"

    # Same manifest verifies cleanly (even with different commit / started_at)
    same_new_commit = T7ArmManifest(**{**manifest.__dict__, "harness_git_commit": "def5678"})
    write_or_verify_arm_manifest(arm_dir, same_new_commit, "2026-11-30T13:00:00+00:00")

    # Different max_output_tokens raises ManifestMismatch
    changed = T7ArmManifest(**{**manifest.__dict__, "max_output_tokens": 16384})
    with pytest.raises(ManifestMismatch, match="max_output_tokens"):
        write_or_verify_arm_manifest(arm_dir, changed, "2026-11-30T13:00:00+00:00")
```

- [ ] **Step 2: Run test to verify it fails**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_arms.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.symptom_eval.t7_arms'`).

- [ ] **Step 3: Write minimal implementation**

Create `backend/scripts/symptom_eval/t7_arms.py`:

```python
"""Frozen T7 arm registry, spend stops, host-pin rules, and per-arm manifest helpers."""
from dataclasses import asdict, dataclass, replace
import json
import os
from typing import Any

from scripts.symptom_eval.run_manifest import ManifestMismatch

PILOT_CASE_IDS: tuple[str, ...] = ("5", "13", "12")
T7_TIMEOUT_SECONDS = 120
T7_NOT_ENFORCED_ON_RESUME = frozenset({"harness_git_commit", "started_at"})

ACCOUNT_SPEND_STOPS: dict[str, float] = {
    "openai": 4.50,
    "anthropic": 2.00,
    "openrouter": 3.00,
}


@dataclass(frozen=True)
class HostOption:
    host_tag: str
    expected_provider: str
    price_in: float
    price_out: float


@dataclass(frozen=True)
class ArmSpec:
    arm_id: str
    kind: str  # "raw" | "pipeline"
    account: str  # "openai" | "anthropic" | "openrouter"
    model_env_var: str
    default_model_id: str
    primary_host: HostOption | None
    fallback_host: HostOption | None
    reasoning_setting: dict[str, Any] | None
    temperature: float | None
    max_output_tokens: int
    price_in: float
    price_out: float
    reserve_prior_usd: float


T7_ARMS: tuple[ArmSpec, ...] = (
    ArmSpec(
        arm_id="raw-gpt6-luna",
        kind="raw",
        account="openai",
        model_env_var="T7_MODEL_GPT6_LUNA",
        default_model_id="gpt-6-luna",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.10,
        price_out=0.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-gpt54-mini",
        kind="raw",
        account="openai",
        model_env_var="T7_MODEL_GPT54_MINI",
        default_model_id="gpt-5.4-mini-2026-03-17",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={"reasoning_effort": "medium"},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.75,
        price_out=4.50,
        reserve_prior_usd=0.10,
    ),
    ArmSpec(
        arm_id="raw-haiku-55",
        kind="raw",
        account="anthropic",
        model_env_var="T7_MODEL_HAIKU_55",
        default_model_id="claude-haiku-5-5",
        primary_host=None,
        fallback_host=None,
        reasoning_setting={
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": "medium"},
        },
        temperature=None,
        max_output_tokens=16384,
        price_in=0.10,
        price_out=0.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-mistral-large",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_MISTRAL_LARGE",
        default_model_id="mistralai/mistral-large-2512",
        primary_host=HostOption("mistral/zdr", "Mistral", 0.50, 1.50),
        fallback_host=HostOption("mistral/eu", "Mistral", 0.55, 1.65),
        reasoning_setting=None,
        temperature=None,
        max_output_tokens=8192,
        price_in=0.50,
        price_out=1.50,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-deepseek-flash",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_DEEPSEEK_FLASH",
        default_model_id="deepseek/deepseek-v4.1-flash",
        primary_host=HostOption("baidu/fp8", "Baidu", 0.0507, 0.2028),
        fallback_host=HostOption("deepinfra/fp8", "DeepInfra", 0.14, 0.42),
        reasoning_setting={"reasoning": {"effort": "medium"}},
        temperature=None,
        max_output_tokens=8192,
        price_in=0.0507,
        price_out=0.2028,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="raw-gpt-oss",
        kind="raw",
        account="openrouter",
        model_env_var="T7_MODEL_GPT_OSS",
        default_model_id="openai/gpt-oss-120b",
        primary_host=HostOption("deepinfra/bf16", "DeepInfra", 0.037, 0.17),
        fallback_host=None,
        reasoning_setting=None,
        temperature=0.2,
        max_output_tokens=8192,
        price_in=0.037,
        price_out=0.17,
        reserve_prior_usd=0.02,
    ),
    ArmSpec(
        arm_id="pipeline-gpt-oss",
        kind="pipeline",
        account="openrouter",
        model_env_var="T7_MODEL_GPT_OSS",
        default_model_id="openai/gpt-oss-120b",
        primary_host=HostOption("deepinfra/bf16", "DeepInfra", 0.037, 0.17),
        fallback_host=None,
        reasoning_setting=None,
        temperature=0.2,
        max_output_tokens=8192,
        price_in=0.037,
        price_out=0.17,
        reserve_prior_usd=0.02,
    ),
)

ARM_BY_ID: dict[str, ArmSpec] = {arm.arm_id: arm for arm in T7_ARMS}


@dataclass(frozen=True)
class T7ArmManifest:
    arm_id: str
    model_id: str
    account: str
    host_pin: str | None
    reasoning_setting: dict[str, Any] | None
    temperature: float | None
    timeout_seconds: int
    max_output_tokens: int
    price_in: float
    price_out: float
    instruction_sha256: str | None
    final_turn_instruction_sha256: str | None
    system_prompt_sha256: str | None
    pipeline_guards: dict[str, Any] | None
    simulator_model: str
    simulator_prompt_sha256: str
    checklists_sha256: str
    variant: str
    repeats: int
    bootstrap_seed: int
    harness_git_commit: str
    backend_tree: str


def resolve_model_id(arm: ArmSpec) -> str:
    value = os.environ.get(arm.model_env_var, "").strip()
    return value or arm.default_model_id


def apply_host_override(arm: ArmSpec, host_tag: str) -> ArmSpec:
    if arm.primary_host is not None and arm.primary_host.host_tag == host_tag:
        return arm
    if arm.fallback_host is not None and arm.fallback_host.host_tag == host_tag:
        fb = arm.fallback_host
        return replace(
            arm,
            primary_host=fb,
            price_in=fb.price_in,
            price_out=fb.price_out,
        )
    raise ValueError(
        f"arm {arm.arm_id!r} does not allow host fallback to {host_tag!r}"
    )


def arm_manifest_path(arm_dir: str) -> str:
    return os.path.join(arm_dir, "manifest.json")


def read_arm_manifest(arm_dir: str) -> dict[str, Any] | None:
    path = arm_manifest_path(arm_dir)
    if not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def write_or_verify_arm_manifest(arm_dir: str, manifest: T7ArmManifest, started_at: str) -> None:
    os.makedirs(arm_dir, exist_ok=True)
    path = arm_manifest_path(arm_dir)
    current = json.loads(json.dumps(asdict(manifest)))
    if not os.path.exists(path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**current, "started_at": started_at}, f, indent=2)
        return
    with open(path, encoding="utf-8") as f:
        stored = json.load(f)
    differing = [
        f"{name}: stored {stored.get(name)!r}, now {value!r}"
        for name, value in current.items()
        if name not in T7_NOT_ENFORCED_ON_RESUME and stored.get(name) != value
    ]
    if differing:
        raise ManifestMismatch(
            f"{path} was written under a different configuration — " + "; ".join(differing)
        )
```

Append the 6 non-secret T7 model-ID variables to `.env.example` (after line 80, before the Doppler comment):

```dotenv
# Evaluation — T7 raw-vs-pipeline comparison (non-secret model IDs)
T7_MODEL_GPT6_LUNA=gpt-6-luna
T7_MODEL_GPT54_MINI=gpt-5.4-mini-2026-03-17
T7_MODEL_HAIKU_55=claude-haiku-5-5
T7_MODEL_MISTRAL_LARGE=mistralai/mistral-large-2512
T7_MODEL_DEEPSEEK_FLASH=deepseek/deepseek-v4.1-flash
T7_MODEL_GPT_OSS=openai/gpt-oss-120b
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_arms.py -v
```
Expected: All 4 tests in `test_t7_arms.py` PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/t7_arms.py .env.example backend/tests/test_t7_arms.py
git commit -m "feat(eval): add T7 arm registry, manifest helpers, and model env vars"
```

**What done looks like:** All 7 arms, spend stops, fallback host rules, manifest write/verify checks, and `.env.example` entries are implemented and tested.

---

### Task 4: Eval-Only Clients, Spend Ledger, `CallRecorder`, and `RecordingSystemAdapter` (`t7_clients.py`)

**Files:**
- Create: `backend/scripts/symptom_eval/t7_clients.py`
- Test: `backend/tests/test_t7_clients.py`
- Test: `backend/tests/test_t7_spend.py`

**Interfaces:**
- Consumes: `BaseLLMClient`, `LLMMessage`, `LLMResponse`, `ToolDefinition` from `llm.base`; `VALID_SEVERITIES` from `services.llm_agent`; `TRIAGE_RESPONSE` from `llm.tools`; `SystemTurnResult`, `SystemUnderTestPort` from `scripts.symptom_eval.system_under_test`; `ArmSpec`, `ACCOUNT_SPEND_STOPS`, `T7_TIMEOUT_SECONDS` from `scripts.symptom_eval.t7_arms`.
- Produces:
  - `T7LLMResponse(LLMResponse)` with `provider: str | None = None`, `provider_cost_usd: float | None = None`, `reasoning_tokens: int = 0`
  - `HostMismatchError(RuntimeError)`
  - `DirectOpenAIClient(model: str, max_output_tokens: int, reasoning_effort: str | None = "medium", timeout: float = 120.0, api_key: str | None = None, sdk_client: Any = None)`
  - `DirectAnthropicClient(model: str, max_output_tokens: int, thinking: dict | None = None, output_config: dict | None = None, timeout: float = 120.0, api_key: str | None = None, sdk_client: Any = None)`
  - `DirectOpenRouterClient(model: str, max_output_tokens: int, host_tag: str, expected_provider: str, reasoning: dict | None = None, temperature: float | None = None, timeout: float = 120.0, api_key: str | None = None, sdk_client: Any = None)`
  - `SpendLedger(ledger_path: str)` + `compute_account_spend(ledger_dir: str) -> dict[str, float]` + `load_ledger_entries(ledger_dir: str) -> list[dict]` + `pre_dispatch_allows(spent_usd: float, in_flight_reserves_usd: float, next_reserve_usd: float, spend_stop_usd: float) -> bool`
  - `CallRecorder(inner: BaseLLMClient, arm: ArmSpec, ledger: SpendLedger)` with `set_context(case_id: str, repeat: int)`, `reset_turn()`, `reset_conversation()`, and properties `turn_invalid_severity_coerced`, `turn_output_limit_reached`, `conversation_summary()`
  - `RecordingSystemAdapter(inner: SystemUnderTestPort, recorder: CallRecorder)`
  - `build_arm_client(arm: ArmSpec, model_id: str, ledger: SpendLedger) -> tuple[BaseLLMClient, CallRecorder]`

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_t7_clients.py`:

```python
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
```

Create `backend/tests/test_t7_spend.py`:

```python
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
    reserved_fail = [e for e in entries if e["status"] == "reserved" and e["case_id"] == "13"][0]
    failed_entry = [e for e in entries if e["status"] == "failed_no_usage" and e["case_id"] == "13"][0]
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
```

- [ ] **Step 2: Run tests to verify they fail**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_clients.py tests/test_t7_spend.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.symptom_eval.t7_clients'`).

- [ ] **Step 3: Write minimal implementation**

Create `backend/scripts/symptom_eval/t7_clients.py`:

```python
"""Eval-only LLM clients, per-call spend ledger, CallRecorder, and RecordingSystemAdapter for T7.

Production backend/llm/ clients and LLMAgent remain untouched.
"""
from dataclasses import dataclass, replace
import glob
import json
import os
import time
from typing import Any
import uuid
from datetime import datetime, timezone

import anthropic
from openai import AsyncOpenAI, DefaultAsyncHttpxClient

from config import llm_retry_attempts
from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from llm.instrumented import InstrumentedLLMClient
from llm.limits import connection_limits
from llm.retry import RetryingLLMClient, shared_retry_budget
from llm.tools import TRIAGE_RESPONSE
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from scripts.symptom_eval.t7_arms import ArmSpec, T7_TIMEOUT_SECONDS
from services.llm_agent import VALID_SEVERITIES

OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"


class HostMismatchError(RuntimeError):
    """Raised when OpenRouter answers from a provider other than the locked host."""


@dataclass
class T7LLMResponse(LLMResponse):
    provider: str | None = None
    provider_cost_usd: float | None = None
    reasoning_tokens: int = 0


def _read_provider_credential(account: str) -> str:
    env_name = "_".join((account.upper(), "API", "KEY"))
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
    ) -> float:
        est_cost = _list_cost_usd(estimated_prompt_tokens, arm.max_output_tokens, arm)
        self._append(
            {
                "status": "reserved",
                "call_id": call_id,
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
    ) -> float:
        cost_usd = _list_cost_usd(prompt_tokens, completion_tokens, arm)
        self._append(
            {
                "status": "settled",
                "recorded_at": datetime.now(timezone.utc).isoformat(),
                "call_id": call_id,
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
    ) -> None:
        self._append(
            {
                "status": "failed_no_usage",
                "call_id": call_id,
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
            settled[call_id] = (account, float(entry["cost_usd"]))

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
        self.turn_invalid_severity_coerced = False
        self.turn_output_limit_reached = False
        self._conv_prompt_tokens = 0
        self._conv_completion_tokens = 0
        self._conv_reasoning_tokens = 0
        self._conv_cost_usd = 0.0
        self._conv_provider_cost_usd = 0.0
        self._conv_has_provider_cost = False
        self._conv_call_latencies: list[float] = []

    @property
    def model_name(self) -> str:
        return self._inner.model_name

    def set_context(self, case_id: str, repeat: int) -> None:
        self._case_id = case_id
        self._repeat = repeat

    def reset_turn(self) -> None:
        self.turn_invalid_severity_coerced = False
        self.turn_output_limit_reached = False

    def reset_conversation(self) -> None:
        self.reset_turn()
        self._conv_prompt_tokens = 0
        self._conv_completion_tokens = 0
        self._conv_reasoning_tokens = 0
        self._conv_cost_usd = 0.0
        self._conv_provider_cost_usd = 0.0
        self._conv_has_provider_cost = False
        self._conv_call_latencies = []

    def conversation_summary(self) -> dict[str, Any]:
        return {
            "prompt_tokens": self._conv_prompt_tokens,
            "completion_tokens": self._conv_completion_tokens,
            "reasoning_tokens": self._conv_reasoning_tokens,
            "estimated_cost_usd": self._conv_cost_usd,
            "provider_cost_usd": self._conv_provider_cost_usd if self._conv_has_provider_cost else None,
            "call_latencies_seconds": list(self._conv_call_latencies),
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
        reserved_usd = self._ledger.reserve(call_id, self._arm, self._case_id, self._repeat, est_prompt)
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
                call_id, self._arm, self._case_id, self._repeat, type(exc).__name__, time.monotonic() - started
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
            )
        else:
            # No usable usage came back: the call may still be billed, so the pre-call reserve stays.
            self._ledger.mark_failed_no_usage(
                call_id, self._arm, self._case_id, self._repeat, "NoUsage", latency
            )
            cost = reserved_usd

        self._conv_prompt_tokens += prompt_tokens
        self._conv_completion_tokens += completion_tokens
        self._conv_reasoning_tokens += reasoning_tokens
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
        return replace(
            result,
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
        budget=shared_retry_budget(),
    )
    instrumented = InstrumentedLLMClient(retrying, provider=arm.account)
    return instrumented, recorder
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_clients.py tests/test_t7_spend.py -v
```
Expected: All tests in `test_t7_clients.py` and `test_t7_spend.py` PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/t7_clients.py backend/tests/test_t7_clients.py backend/tests/test_t7_spend.py
git commit -m "feat(eval): add T7 direct/OpenRouter clients, call recorder, and spend ledger"
```

**What done looks like:** All three eval-only clients enforce `max_output_tokens`, host pins, and reasoning settings without touching `backend/llm/`, `CallRecorder` reserves/settles/retains spend and detects coercion/truncation, and `RecordingSystemAdapter` propagates flags onto `SystemTurnResult`. A successful reply without usable usage keeps the pre-call reserve, and the reserve estimate counts tool definitions.

---

### Task 5: Raw-Model Adapter and Strict `SEVERITY:` Parser (`raw_adapter.py`)

**Files:**
- Create: `backend/scripts/symptom_eval/raw_adapter.py`
- Test: `backend/tests/test_t7_raw_adapter.py`

**Interfaces:**
- Consumes: `BaseLLMClient`, `LLMMessage` from `llm.base`; `run_sync` from `llm.sync`; `VALID_SEVERITIES`, `triage_max_followups` from `services.llm_agent`; `SystemTurnResult`, `SystemUnderTestPort` from `scripts.symptom_eval.system_under_test`.
- Produces:
  - `RAW_SYSTEM_INSTRUCTION: str` (verbatim from approved spec Section 5)
  - `RAW_FINAL_TURN_INSTRUCTION: str` (verbatim from approved spec Section 5)
  - `ParsedSeverity(severity: str | None, parse_status: str | None, severity_line_was_last: bool | None)`
  - `parse_severity_response(text: str) -> ParsedSeverity`
  - `RawModelAdapter(client: BaseLLMClient, max_followups: int | None = None)`

- [ ] **Step 1: Write the failing test**

Create `backend/tests/test_t7_raw_adapter.py`:

```python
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
```

- [ ] **Step 2: Run test to verify it fails**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_raw_adapter.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.symptom_eval.raw_adapter'`).

- [ ] **Step 3: Write minimal implementation**

Create `backend/scripts/symptom_eval/raw_adapter.py`:

```python
"""RawModelAdapter and strict SEVERITY: line parser for T7 raw-model arms."""
from dataclasses import dataclass
import re

from llm.base import BaseLLMClient, LLMMessage
from llm.sync import run_sync
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from services.llm_agent import VALID_SEVERITIES, triage_max_followups

RAW_SYSTEM_INSTRUCTION = """\
You are triaging a patient based on their symptoms. Classify their urgency using exactly one of these four severity levels:
- routine   — non-urgent, can wait days (minor cold, routine check-up)
- moderate  — should be seen within hours (persistent fever, mild injury)
- urgent    — needs care within 1-2 hours (high fever in child, moderate pain)
- emergent  — immediate emergency care needed (chest pain, difficulty breathing, stroke signs, severe bleeding)

You may ask focused follow-up questions before deciding, up to 4 follow-up turns, or decide right away if you have enough information.
Do not diagnose a medical condition or recommend medications, treatments, or home remedies.
When you are ready to decide, give your brief guidance to the patient and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>
Do not write a SEVERITY line until you are ready to finish the triage."""

RAW_FINAL_TURN_INSTRUCTION = """\
You have reached the maximum number of follow-up turns. Do not ask any more questions. Based on what the patient has shared so far, give your brief guidance now and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>"""

_SEVERITY_LINE_RE = re.compile(r"^[\s*_#`>]*SEVERITY\s*:\s*(.*)$", re.IGNORECASE)
_VALUE_STRIP_CHARS = " \t\r\n*_`."


@dataclass(frozen=True)
class ParsedSeverity:
    severity: str | None
    parse_status: str | None  # "valid" | "malformed" | None (no SEVERITY line)
    severity_line_was_last: bool | None


def parse_severity_response(text: str) -> ParsedSeverity:
    lines = text.splitlines()
    non_empty_indices = [idx for idx, line in enumerate(lines) if line.strip()]
    last_non_empty = non_empty_indices[-1] if non_empty_indices else -1

    matches: list[tuple[int, str]] = []
    for idx, line in enumerate(lines):
        m = _SEVERITY_LINE_RE.match(line)
        if m:
            raw_val = m.group(1).strip(_VALUE_STRIP_CHARS).lower()
            matches.append((idx, raw_val))

    if not matches:
        return ParsedSeverity(severity=None, parse_status=None, severity_line_was_last=None)

    values = {val for _, val in matches}
    if len(values) != 1:
        return ParsedSeverity(severity=None, parse_status="malformed", severity_line_was_last=None)

    only_val = next(iter(values))
    if only_val not in VALID_SEVERITIES:
        return ParsedSeverity(severity=None, parse_status="malformed", severity_line_was_last=None)

    was_last = any(idx == last_non_empty for idx, _ in matches)
    return ParsedSeverity(severity=only_val, parse_status="valid", severity_line_was_last=was_last)


class RawModelAdapter(SystemUnderTestPort):
    """Standalone tool-free model adapter with 5th-reply parity and strict SEVERITY parsing."""

    def __init__(self, client: BaseLLMClient, max_followups: int | None = None) -> None:
        self._client = client
        self._max_followups = max_followups if max_followups is not None else triage_max_followups()

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        user_turns = sum(1 for m in history if m.get("role") == "user")
        is_final_turn = user_turns >= self._max_followups

        system_prompt = (
            f"{RAW_SYSTEM_INSTRUCTION}\n\n{RAW_FINAL_TURN_INSTRUCTION}"
            if is_final_turn
            else RAW_SYSTEM_INSTRUCTION
        )
        messages = [LLMMessage(role="system", content=system_prompt)]
        for h in history:
            messages.append(LLMMessage(role=h["role"], content=h["content"]))
        messages.append(LLMMessage(role="user", content=patient_message))

        resp = run_sync(self._client.chat(messages=messages, tools=None))
        text = resp.content or ""
        usage = resp.usage or {}
        tokens_used = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        output_limit_reached = resp.finish_reason == "length"

        parsed = parse_severity_response(text)
        if parsed.parse_status == "valid":
            return SystemTurnResult(
                response_text=text,
                severity=parsed.severity,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="valid",
                severity_line_was_last=parsed.severity_line_was_last,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        if parsed.parse_status == "malformed":
            return SystemTurnResult(
                response_text=text,
                severity=None,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="malformed",
                severity_line_was_last=None,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        if is_final_turn:
            return SystemTurnResult(
                response_text=text,
                severity=None,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="exhausted",
                severity_line_was_last=None,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        return SystemTurnResult(
            response_text=text,
            severity=None,
            reasoning=None,
            graph_context_matched=False,
            tokens_used=tokens_used,
            conversation_ended=False,
            parse_status=None,
            severity_line_was_last=None,
            invalid_severity_coerced=False,
            output_limit_reached=output_limit_reached,
        )
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_raw_adapter.py -v
```
Expected: All tests in `test_t7_raw_adapter.py` PASS.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/raw_adapter.py backend/tests/test_t7_raw_adapter.py
git commit -m "feat(eval): add RawModelAdapter and strict SEVERITY parser"
```

**What done looks like:** `parse_severity_response` and `RawModelAdapter` pass all parser, 5th-reply parity, no-coercion, and no-sixth-turn tests.

---

### Task 6: T7 Parallel Resumable CLI, Shard Store, Pilot Gate, and Report Generator (`t7_cli.py`)

**Files:**
- Create: `backend/scripts/symptom_eval/t7_cli.py`
- Test: `backend/tests/test_t7_resilience.py`
- Test: `backend/tests/test_t7_cli.py`

**Interfaces:**
- Consumes:
  - `T7_ARMS`, `ARM_BY_ID`, `ACCOUNT_SPEND_STOPS`, `PILOT_CASE_IDS`, `T7_TIMEOUT_SECONDS`, `T7ArmManifest`, `apply_host_override`, `read_arm_manifest`, `resolve_model_id`, `write_or_verify_arm_manifest` from `scripts.symptom_eval.t7_arms`
  - `CallRecorder`, `HostMismatchError`, `RecordingSystemAdapter`, `SpendLedger`, `build_arm_client`, `compute_account_spend`, `load_ledger_entries`, `pre_dispatch_allows` from `scripts.symptom_eval.t7_clients`
  - `RAW_FINAL_TURN_INSTRUCTION`, `RAW_SYSTEM_INSTRUCTION`, `RawModelAdapter` from `scripts.symptom_eval.raw_adapter`
  - `compare_entry_groups`, `over_triage_summary`, `verdict_from_interval` from `scripts.symptom_eval.compare_legs`
  - `score_vignette` from `scripts.symptom_eval.confusion_matrix`
  - `run_vignette_conversation` from `scripts.symptom_eval.conversation_runner`
  - `ClaudeCliClient` from `scripts.symptom_eval.claude_cli_client`
  - `AnthropicPatientSimulator`, `SIMULATOR_SYSTEM_PROMPT` from `scripts.symptom_eval.patient_simulator`
  - `LiveLLMAgentAdapter`, `SystemTurnResult`, `SystemUnderTestPort` from `scripts.symptom_eval.system_under_test`
  - `checklists_dir_for`, `load_all_vignettes` from `scripts.symptom_eval.vignette_loader`
  - `hash_directory`, `sha256_text` from `scripts.symptom_eval.run_manifest`
  - `CODE_PATHS`, `EXIT_FAILURES`, `EXIT_SPEND_STOP`, `MAX_WORKERS`, `RESULTS_DIR`, `required_mode_problems`, `uncommitted_code` from `scripts.symptom_eval.invariant_cli`
- Produces:
  - `T7CheckpointRecord` dataclass and `T7ShardStore`
  - `round_robin_jobs(arms, case_ids, repeats)`
  - `project_repeats(pilot_spend_by_account, pilot_records, arms, spend_stops)`
  - `evaluate_pilot_gates(records, ledger_entries)`
  - `generate_report(run_dir, out_path, repeats=None)`
  - CLI entry point `main(argv=None)` with subcommands `pilot`, `run`, `worker`, `report`.

- [ ] **Step 1: Write the failing tests**

Create `backend/tests/test_t7_resilience.py`:

```python
import asyncio
import json

import pytest

from llm.base import BaseLLMClient, LLMMessage, LLMResponse, ToolDefinition
from llm.retry import RetryingLLMClient
from scripts.symptom_eval.confusion_matrix import ConfusionMatrixRow
from scripts.symptom_eval.t7_arms import ARM_BY_ID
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
    report_text = open(report_path, encoding="utf-8").read()
    assert "raw-gpt6-luna(5, rep=0)" in report_text
    assert "| raw-gpt6-luna | 1 |" in report_text
```

Create `backend/tests/test_t7_cli.py`:

```python
import json
import os

import pytest

from scripts.symptom_eval.invariant_cli import RESULTS_DIR
from scripts.symptom_eval.t7_arms import T7_ARMS
from scripts.symptom_eval.t7_cli import (
    evaluate_pilot_gates,
    main,
    project_repeats,
)


def test_dry_run_refuses_results_dir() -> None:
    bad_dir = os.path.join(RESULTS_DIR, "should-fail")
    with pytest.raises(SystemExit, match="dry-run"):
        main(["pilot", "--run-dir", bad_dir, "--dry-run"])


def test_dry_run_pilot_full_and_report_end_to_end(tmp_path, capsys) -> None:
    run_dir = str(tmp_path / "t7-run")
    report_path = str(tmp_path / "report.md")

    # 1. Pilot dry-run with 2 workers
    main(["pilot", "--run-dir", run_dir, "--workers", "2", "--dry-run"])
    pilot_out = capsys.readouterr().out
    assert "done=21 failed=0 of=21" in pilot_out
    assert os.path.exists(os.path.join(run_dir, "pilot", "locked-hosts.json"))

    # 2. Full dry-run with 2 repeats and 2 workers
    main(["run", "--run-dir", run_dir, "--repeats", "2", "--workers", "2", "--dry-run"])
    full_out = capsys.readouterr().out
    assert f"done={27 * 2 * 7} failed=0 of={27 * 2 * 7}" in full_out

    # 3. Resume dry-run skips all completed keys (zero duplicate entries)
    main(["run", "--run-dir", run_dir, "--repeats", "2", "--workers", "2", "--dry-run"])
    resume_out = capsys.readouterr().out
    assert f"done={27 * 2 * 7} failed=0 of={27 * 2 * 7}" in resume_out

    # 4. Report generation
    main(["report", "--run-dir", run_dir, "--out", report_path, "--repeats", "2"])
    text = open(report_path, encoding="utf-8").read()
    assert "DRY RUN" in text
    assert "99.17%" in text
    assert "95%" in text
    assert "approximate" in text.lower()
    assert "pipeline-gpt-oss" in text
    assert "raw-gpt-oss" in text
    assert "Facility claims" in text or "facility claims" in text.lower()
    assert "output_limit_reached" in text or "Output-limit" in text


def test_incomplete_run_emits_no_verdict_and_lists_missing(tmp_path) -> None:
    run_dir = str(tmp_path / "t7-incomplete")
    report_path = str(tmp_path / "incomplete.md")

    # Pilot only, then delete one shard or create partial full dir
    main(["pilot", "--run-dir", run_dir, "--workers", "1", "--dry-run"])
    os.makedirs(os.path.join(run_dir, "full", "pipeline-gpt-oss"), exist_ok=True)
    main(["report", "--run-dir", run_dir, "--out", report_path, "--repeats", "2"])
    text = open(report_path, encoding="utf-8").read()
    assert "INCOMPLETE" in text
    assert "| Win |" not in text
    assert "| Loss |" not in text
    assert "| Inconclusive |" not in text
    assert "raw-gpt6-luna" in text


def test_pilot_gate_fails_on_output_limit_hit() -> None:
    from scripts.symptom_eval.t7_cli import T7CheckpointRecord

    rec = T7CheckpointRecord(
        status="done",
        arm_id="raw-gpt6-luna",
        variant="lay",
        case_id="5",
        repeat=0,
        completed_at="2026-11-30T12:00:00+00:00",
        confusion_row={"case_id": "5", "predicted": "emergent", "gold": "emergent", "correct": True, "under_triaged": False},
        parse_status="valid",
        severity_line_was_last=True,
        invalid_severity_coerced=False,
        output_limit_reached=True,
        final_reasoning=None,
        prompt_tokens=100,
        completion_tokens=8192,
        reasoning_tokens=7000,
        estimated_cost_usd=0.004,
        provider_cost_usd=None,
        total_latency_seconds=2.0,
        call_latencies_seconds=[2.0],
        transcript=[{"turn_index": 0, "output_limit_reached": True}],
    )
    failures = evaluate_pilot_gates([rec], [])
    assert any("raw-gpt6-luna" in f and "case=5" in f and "turn=0" in f for f in failures)


def test_project_repeats_chooses_3_or_2_or_none() -> None:
    pilot_spend = {"openai": 0.10, "anthropic": 0.05, "openrouter": 0.05}
    # 0.009: the four OpenRouter arms cost 0.05 + 4*0.009*81 = 2.97, inside the $3 stop.
    mean_costs = {arm.arm_id: 0.009 for arm in T7_ARMS}
    rec3, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec3 == 3

    # Make raw-gpt54-mini expensive enough that 3 repeats exceeds $4.50 but 2 repeats fits
    mean_costs["raw-gpt54-mini"] = 0.06  # 0.10 + (0.01 + 0.06)*81 = 5.77 > 4.50; at 54 = 3.88 <= 4.50
    rec2, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec2 == 2

    mean_costs["raw-gpt54-mini"] = 0.20
    rec_none, _ = project_repeats(pilot_spend, mean_costs, T7_ARMS, {"openai": 4.50, "anthropic": 2.00, "openrouter": 3.00})
    assert rec_none is None


@pytest.mark.parametrize("done,failed", [(18, 3), (20, 0)])
def test_incomplete_pilot_exits_with_failure_and_locks_no_hosts(tmp_path, monkeypatch, done, failed) -> None:
    from scripts.symptom_eval import t7_cli

    monkeypatch.setattr(t7_cli, "_run_pool", lambda *a, **k: (done, failed, 21, False))
    args = t7_cli.build_parser().parse_args(["pilot", "--run-dir", str(tmp_path), "--dry-run"])
    with pytest.raises(SystemExit) as stopped:
        t7_cli.pilot_command(args)
    assert stopped.value.code == t7_cli.EXIT_FAILURES
    assert not (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).exists()


def test_reset_arm_keeps_spend_and_clears_the_violation_and_host_lock(tmp_path) -> None:
    from scripts.symptom_eval import t7_cli
    from scripts.symptom_eval.t7_clients import SpendLedger, compute_account_spend

    arm = next(a for a in T7_ARMS if a.arm_id == "raw-deepseek-flash")
    SpendLedger(str(tmp_path / "ledger" / "worker-0.jsonl")).reserve("c1", arm, "5", 0, 1000)
    before = compute_account_spend(str(tmp_path / "ledger"))
    store = t7_cli.T7ShardStore(str(tmp_path), "pilot", worker_id=0)
    store.write_host_violation(arm.arm_id, "wrong host")
    (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).write_text("{}")

    t7_cli.main(["reset-arm", "--run-dir", str(tmp_path), "--phase", "pilot", "--arm", arm.arm_id])

    assert store.host_violation_reason(arm.arm_id) is None
    assert not (tmp_path / "pilot" / t7_cli.LOCKED_HOSTS_FILE).exists()
    assert (tmp_path / "rejected" / "pilot" / f"{arm.arm_id}-1").is_dir()
    assert compute_account_spend(str(tmp_path / "ledger")) == before
    assert before["openrouter"] > 0


def test_a_dead_worker_is_recorded_as_a_failed_conversation(tmp_path, monkeypatch) -> None:
    import subprocess
    import sys

    from scripts.symptom_eval import t7_cli

    real_popen = subprocess.Popen

    def dying_popen(cmd, **kwargs):  # reads one job, then exits without answering
        return real_popen([sys.executable, "-c", "import sys; sys.stdin.readline()"], **kwargs)

    monkeypatch.setattr(t7_cli.subprocess, "Popen", dying_popen)
    done, failed, total, _ = t7_cli._run_pool(
        str(tmp_path), "full", [T7_ARMS[0]], ["5"], repeats=1, workers=1, dry_run=True
    )
    assert (done, failed, total) == (0, 1, 1)
    shard = tmp_path / "full" / T7_ARMS[0].arm_id / "shard-0.jsonl"
    assert "WorkerExited" in shard.read_text()


def test_the_pilot_gate_ignores_calls_from_a_reset_attempt(tmp_path) -> None:
    from scripts.symptom_eval import t7_cli

    store = t7_cli.T7ShardStore(str(tmp_path), "pilot")
    arm_dir = tmp_path / "pilot" / "raw-gpt6-luna"
    arm_dir.mkdir(parents=True)
    manifest = {"started_at": "2026-12-01T12:00:00+00:00"}
    original = t7_cli.read_arm_manifest
    t7_cli.read_arm_manifest = lambda path: manifest if path == str(arm_dir) else None
    try:
        old = {"arm_id": "raw-gpt6-luna", "recorded_at": "2026-12-01T11:00:00+00:00"}
        new = {"arm_id": "raw-gpt6-luna", "recorded_at": "2026-12-01T12:05:00+00:00"}
        assert t7_cli.current_attempt_entries(store, [old, new]) == [new]
    finally:
        t7_cli.read_arm_manifest = original
```

- [ ] **Step 2: Run tests to verify they fail**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_resilience.py tests/test_t7_cli.py -v
```
Expected: FAIL (`ModuleNotFoundError: No module named 'scripts.symptom_eval.t7_cli'`).

- [ ] **Step 3: Write minimal implementation**

Create `backend/scripts/symptom_eval/t7_cli.py`:

```python
"""T7 CLI: resumable 6-worker parallel runner, pilot gate, spend stops, and report generator.

Invocation (from backend/, via pydev Python):
    python -m scripts.symptom_eval.t7_cli pilot --run-dir <dir> [--workers 6] [--dry-run]
    python -m scripts.symptom_eval.t7_cli run --run-dir <dir> --repeats <2|3> [--workers 6] [--dry-run]
    python -m scripts.symptom_eval.t7_cli report --run-dir <dir> --out <report.md>
"""
import argparse
from collections import defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import glob
import hashlib
import json
import os
import selectors
import statistics
import subprocess
import sys
from typing import Any

from config import (
    emergency_mismatch_mode,
    followup_style,
    groundedness_guard_mode,
    llm_retry_attempts,
    red_flag_floor_mode,
    situation_summary_enabled,
    slot_buttons_enabled,
)
from llm.prompts import build_system_prompt
from scripts.symptom_eval.ablation import MAX_CONSECUTIVE_FAILURES
from scripts.symptom_eval.claude_cli_client import ClaudeCliClient
from scripts.symptom_eval.compare_legs import (
    compare_entry_groups,
    over_triage_summary,
    verdict_from_interval,
)
from scripts.symptom_eval.confusion_matrix import score_vignette
from scripts.symptom_eval.conversation_runner import run_vignette_conversation
from scripts.symptom_eval.domain import SEVERITY_RANK, Vignette
from scripts.symptom_eval.dry_run import DRY_RUN_MODEL, FakeSimulator
from scripts.symptom_eval.invariant_cli import (
    BACKEND_DIR,
    BOOTSTRAP_SEED,
    EXIT_FAILURES,
    EXIT_SPEND_STOP,
    HERE,
    MAX_WORKERS,
    RESULTS_DIR,
    required_mode_problems,
    uncommitted_code,
)
from scripts.symptom_eval.patient_simulator import (
    SIMULATOR_SYSTEM_PROMPT,
    AnthropicPatientSimulator,
    PatientSimulatorPort,
)
from scripts.symptom_eval.raw_adapter import (
    RAW_FINAL_TURN_INSTRUCTION,
    RAW_SYSTEM_INSTRUCTION,
    RawModelAdapter,
)
from scripts.symptom_eval.run_manifest import ManifestMismatch, hash_directory, sha256_text
from scripts.symptom_eval.system_under_test import (
    LiveLLMAgentAdapter,
    SystemTurnResult,
    SystemUnderTestPort,
)
from scripts.symptom_eval.t7_arms import (
    ACCOUNT_SPEND_STOPS,
    ARM_BY_ID,
    PILOT_CASE_IDS,
    T7_ARMS,
    T7_TIMEOUT_SECONDS,
    ArmSpec,
    T7ArmManifest,
    apply_host_override,
    read_arm_manifest,
    resolve_model_id,
    write_or_verify_arm_manifest,
)
from scripts.symptom_eval.t7_clients import (
    CallRecorder,
    HostMismatchError,
    RecordingSystemAdapter,
    SpendLedger,
    build_arm_client,
    compute_account_spend,
    load_ledger_entries,
    pre_dispatch_allows,
)
from scripts.symptom_eval.vignette_loader import checklists_dir_for, load_all_vignettes
from services.llm_agent import (
    CLASSIFY_TEMPERATURE,
    RESPONSE_TEMPERATURE,
    triage_context_window,
    triage_max_followups,
    triage_min_turns,
)

T7_BOOTSTRAP_RESAMPLES = 50_000
T7_BONFERRONI_CONFIDENCE = 1.0 - 0.05 / 6.0
HOST_VIOLATION_FILE = "host-violation.txt"
LOCKED_HOSTS_FILE = "locked-hosts.json"


@dataclass
class T7CheckpointRecord:
    status: str
    arm_id: str
    variant: str
    case_id: str
    repeat: int
    completed_at: str
    confusion_row: dict[str, Any]
    parse_status: str | None
    severity_line_was_last: bool | None
    invalid_severity_coerced: bool
    output_limit_reached: bool
    final_reasoning: str | None
    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int
    estimated_cost_usd: float
    provider_cost_usd: float | None
    total_latency_seconds: float
    call_latencies_seconds: list[float]
    transcript: list[dict[str, Any]]


class T7ShardStore:
    """Per-shard JSONL checkpoint store under <run-dir>/{pilot,full}/<arm_id>/shard-<id>.jsonl."""

    def __init__(self, run_dir: str, phase: str, worker_id: int | None = None) -> None:
        self._run_dir = run_dir
        self._phase = phase
        self._worker_id = worker_id

    def arm_dir(self, arm_id: str) -> str:
        return os.path.join(self._run_dir, self._phase, arm_id)

    def _shard_path(self, arm_id: str) -> str:
        if self._worker_id is None:
            raise RuntimeError("worker_id is required to append to a shard")
        d = self.arm_dir(arm_id)
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, f"shard-{self._worker_id}.jsonl")

    def append_done(self, record: T7CheckpointRecord) -> None:
        path = self._shard_path(record.arm_id)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(asdict(record)) + "\n")
            f.flush()

    def append_error(self, arm_id: str, case_id: str, repeat: int, error_type: str) -> None:
        path = self._shard_path(arm_id)
        entry = {
            "status": "error",
            "arm_id": arm_id,
            "variant": "lay",
            "case_id": case_id,
            "repeat": repeat,
            "error_type": error_type,
            "recorded_at": datetime.now(timezone.utc).isoformat(),
        }
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")
            f.flush()

    def write_host_violation(self, arm_id: str, reason: str) -> None:
        d = self.arm_dir(arm_id)
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, HOST_VIOLATION_FILE), "w", encoding="utf-8") as f:
            f.write(reason + "\n")

    def host_violation_reason(self, arm_id: str) -> str | None:
        path = os.path.join(self.arm_dir(arm_id), HOST_VIOLATION_FILE)
        if not os.path.exists(path):
            return None
        with open(path, encoding="utf-8") as f:
            return f.read().strip()

    def load_arm(self, arm_id: str) -> list[T7CheckpointRecord]:
        d = self.arm_dir(arm_id)
        if not os.path.isdir(d):
            return []
        seen: dict[tuple[str, int], T7CheckpointRecord] = {}
        for path in sorted(glob.glob(os.path.join(glob.escape(d), "shard-*.jsonl"))):
            with open(path, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    data = json.loads(line)
                    if data.get("status") != "done":
                        continue
                    rec = T7CheckpointRecord(**data)
                    seen[(rec.case_id, rec.repeat)] = rec
        return list(seen.values())

    def load_all_done_keys(self) -> set[tuple[str, str, int]]:
        done: set[tuple[str, str, int]] = set()
        for arm in T7_ARMS:
            for rec in self.load_arm(arm.arm_id):
                done.add((rec.arm_id, rec.case_id, rec.repeat))
        return done


def round_robin_jobs(
    arm_ids: list[str], case_ids: list[str], repeats: int
) -> list[tuple[str, str, int]]:
    return [
        (arm_id, case_id, repeat)
        for repeat in range(repeats)
        for case_id in case_ids
        for arm_id in arm_ids
    ]


def _git(*command: str) -> str:
    result = subprocess.run(["git", *command], cwd=HERE, capture_output=True, text=True, check=False)
    return result.stdout.strip() or "unknown"


class _DryRunT7System(SystemUnderTestPort):
    """Deterministic zero-network stand-in for --dry-run testing."""

    def __init__(self, arm: ArmSpec) -> None:
        self._arm = arm

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        severities = tuple(SEVERITY_RANK)
        digest = int(
            hashlib.sha1(f"{self._arm.arm_id}|{conversation_id}".encode(), usedforsecurity=False).hexdigest(),
            16,
        )
        sev = severities[digest % len(severities)]
        return SystemTurnResult(
            response_text=f"DRY RUN guidance\nSEVERITY: {sev}",
            severity=sev,
            reasoning="dry run" if self._arm.kind == "pipeline" else None,
            graph_context_matched=False,
            tokens_used=120,
            conversation_ended=True,
            parse_status="valid" if self._arm.kind == "raw" else None,
            severity_line_was_last=True if self._arm.kind == "raw" else None,
            invalid_severity_coerced=False,
            output_limit_reached=False,
        )


def _resolve_arms(host_overrides: dict[str, str]) -> list[ArmSpec]:
    resolved: list[ArmSpec] = []
    for arm in T7_ARMS:
        if arm.arm_id in host_overrides:
            resolved.append(apply_host_override(arm, host_overrides[arm.arm_id]))
        else:
            resolved.append(arm)
    return resolved


def _parse_host_overrides(items: list[str] | None) -> dict[str, str]:
    overrides: dict[str, str] = {}
    for item in items or []:
        if "=" not in item:
            raise SystemExit(f"Invalid --host-override {item!r}; expected arm_id=host_tag")
        arm_id, host_tag = item.split("=", 1)
        if arm_id not in ARM_BY_ID:
            raise SystemExit(f"Unknown arm_id in --host-override: {arm_id!r}")
        overrides[arm_id] = host_tag
    return overrides


def _build_arm_manifest(
    arm: ArmSpec,
    repeats: int,
    dry_run: bool,
    simulator_model: str,
    checklists_sha: str,
    commit: str,
    backend_tree: str,
) -> T7ArmManifest:
    model_id = DRY_RUN_MODEL if dry_run else resolve_model_id(arm)
    pipeline_guards = None
    system_prompt_sha = None
    instr_sha = None
    final_instr_sha = None
    if arm.kind == "pipeline":
        system_prompt_sha = sha256_text(build_system_prompt(triage_max_followups(), "legacy", False))
        pipeline_guards = {
            "followup_style": followup_style(),
            "slot_buttons_enabled": slot_buttons_enabled(),
            "situation_summary_enabled": situation_summary_enabled(),
            "red_flag_floor_mode": red_flag_floor_mode(),
            "emergency_mismatch_mode": emergency_mismatch_mode(),
            "groundedness_guard_mode": groundedness_guard_mode(),
            "system_temperature": CLASSIFY_TEMPERATURE,
            "system_response_temperature": RESPONSE_TEMPERATURE,
            "system_min_turns": triage_min_turns(),
            "system_max_followups": triage_max_followups(),
            "system_context_window": triage_context_window(),
            "retry_max_attempts": llm_retry_attempts(),
        }
    else:
        instr_sha = sha256_text(RAW_SYSTEM_INSTRUCTION)
        final_instr_sha = sha256_text(RAW_FINAL_TURN_INSTRUCTION)

    return T7ArmManifest(
        arm_id=arm.arm_id,
        model_id=model_id,
        account=arm.account,
        host_pin=arm.primary_host.host_tag if arm.primary_host else None,
        reasoning_setting=arm.reasoning_setting,
        temperature=arm.temperature,
        timeout_seconds=T7_TIMEOUT_SECONDS,
        max_output_tokens=arm.max_output_tokens,
        price_in=arm.price_in,
        price_out=arm.price_out,
        instruction_sha256=instr_sha,
        final_turn_instruction_sha256=final_instr_sha,
        system_prompt_sha256=system_prompt_sha,
        pipeline_guards=pipeline_guards,
        simulator_model=simulator_model,
        simulator_prompt_sha256=sha256_text(SIMULATOR_SYSTEM_PROMPT),
        checklists_sha256=checklists_sha,
        variant="lay",
        repeats=repeats,
        bootstrap_seed=BOOTSTRAP_SEED,
        harness_git_commit=commit,
        backend_tree=backend_tree,
    )


def evaluate_pilot_gates(
    records: list[T7CheckpointRecord],
    ledger_entries: list[dict[str, Any]],
) -> list[str]:
    failures: list[str] = []
    for rec in records:
        if rec.confusion_row.get("predicted") is None:
            failures.append(
                f"unclassified: arm={rec.arm_id} case={rec.case_id} parse_status={rec.parse_status}"
            )
        if rec.output_limit_reached:
            hit_turns = [t.get("turn_index") for t in rec.transcript if t.get("output_limit_reached")]
            for tidx in hit_turns or ["unknown"]:
                failures.append(f"output_limit_reached: arm={rec.arm_id} case={rec.case_id} turn={tidx}")
    for entry in ledger_entries:
        if entry.get("status") == "settled" and entry.get("output_limit_reached"):
            msg = f"ledger output_limit_reached: arm={entry['arm_id']} case={entry['case_id']}"
            if msg not in failures:
                failures.append(msg)
    return failures


def project_repeats(
    pilot_spend_by_account: dict[str, float],
    mean_convo_usd_by_arm: dict[str, float],
    arms: tuple[ArmSpec, ...] | list[ArmSpec],
    spend_stops: dict[str, float],
) -> tuple[int | None, dict[int, dict[str, float]]]:
    projections: dict[int, dict[str, float]] = {}
    for repeats in (3, 2):
        by_acc: dict[str, float] = {}
        for account in spend_stops:
            arm_sum = sum(
                mean_convo_usd_by_arm.get(arm.arm_id, 0.0) * 27 * repeats
                for arm in arms
                if arm.account == account
            )
            by_acc[account] = pilot_spend_by_account.get(account, 0.0) + arm_sum
        projections[repeats] = by_acc

    if all(projections[3][acc] <= stop for acc, stop in spend_stops.items()):
        return 3, projections
    if all(projections[2][acc] <= stop for acc, stop in spend_stops.items()):
        return 2, projections
    return None, projections


def current_attempt_entries(store: "T7ShardStore", entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Ledger entries from each arm's current attempt. Spend still counts every entry."""
    current: list[dict[str, Any]] = []
    for entry in entries:
        manifest = read_arm_manifest(store.arm_dir(entry.get("arm_id", "")))
        started = (manifest or {}).get("started_at")
        recorded = entry.get("recorded_at")
        if started and recorded and datetime.fromisoformat(recorded) >= datetime.fromisoformat(started):
            current.append(entry)
    return current


def reset_arm(run_dir: str, phase: str, arm_id: str) -> str:
    """Set one arm's results aside (host violation, fallback host or new output cap). The ledger is
    never touched, so the spend stops keep counting every earlier call."""
    if arm_id not in {arm.arm_id for arm in T7_ARMS}:
        raise SystemExit(f"unknown arm {arm_id!r}")
    source = T7ShardStore(run_dir, phase).arm_dir(arm_id)
    if not os.path.isdir(source):
        raise SystemExit(f"nothing to reset: {source} does not exist")
    rejected = os.path.join(run_dir, "rejected", phase)
    os.makedirs(rejected, exist_ok=True)
    number = 1
    while os.path.exists(os.path.join(rejected, f"{arm_id}-{number}")):
        number += 1
    target = os.path.join(rejected, f"{arm_id}-{number}")
    os.rename(source, target)
    locked = os.path.join(run_dir, "pilot", LOCKED_HOSTS_FILE)
    if phase == "pilot" and os.path.exists(locked):
        os.remove(locked)  # the pilot must pass again before a full run
    return target


def reset_arm_command(args: argparse.Namespace) -> None:
    print(f"moved to {reset_arm(args.run_dir, args.phase, args.arm)}; spend ledger unchanged", flush=True)


def _same_day_status(run_dir: str, phase: str) -> str:
    timestamps: list[datetime] = []
    store = T7ShardStore(run_dir, phase)
    for arm in T7_ARMS:
        manifest = read_arm_manifest(store.arm_dir(arm.arm_id))
        if manifest and manifest.get("started_at"):
            timestamps.append(datetime.fromisoformat(manifest["started_at"]))
        for rec in store.load_arm(arm.arm_id):
            timestamps.append(datetime.fromisoformat(rec.completed_at))
    if len(timestamps) < 2:
        return "ok"
    earliest, latest = min(timestamps), max(timestamps)
    span_hours = (latest - earliest).total_seconds() / 3600.0
    if span_hours > 24.0 or earliest.date() != latest.date():
        return f"WARN({span_hours:.1f}h)"
    return "ok"


def _format_summary_line(
    done: int, failed: int, total: int, spend: dict[str, float], same_day: str, dry_run: bool
) -> str:
    prefix = "DRY RUN " if dry_run else ""
    spend_str = " ".join(
        f"{acc}={spend.get(acc, 0.0):.2f}/{stop:.2f}"
        for acc, stop in ACCOUNT_SPEND_STOPS.items()
    )
    return f"{prefix}done={done} failed={failed} of={total} spend_usd({spend_str}) same_day={same_day}"


def _run_pool(
    run_dir: str,
    phase: str,
    arms: list[ArmSpec],
    case_ids: list[str],
    repeats: int,
    workers: int,
    dry_run: bool,
    locked_hosts_path: str | None = None,
) -> tuple[int, int, int, bool]:
    store = T7ShardStore(run_dir, phase)
    done_keys = store.load_all_done_keys()
    arm_map = {arm.arm_id: arm for arm in arms}
    all_jobs = round_robin_jobs([arm.arm_id for arm in arms], case_ids, repeats)
    pending = [j for j in all_jobs if j not in done_keys]

    if not pending:
        return len(all_jobs), 0, len(all_jobs), False

    ledger_dir = os.path.join(run_dir, "ledger")
    os.makedirs(ledger_dir, exist_ok=True)
    num_workers = min(workers, len(pending))
    procs: list[subprocess.Popen[str]] = []
    for wid in range(num_workers):
        cmd = [
            sys.executable,
            "-m",
            "scripts.symptom_eval.t7_cli",
            "worker",
            "--run-dir",
            os.path.abspath(run_dir),
            "--phase",
            phase,
            "--worker-id",
            str(wid),
        ]
        if dry_run:
            cmd.append("--dry-run")
        if locked_hosts_path:
            cmd += ["--locked-hosts", os.path.abspath(locked_hosts_path)]
        procs.append(
            subprocess.Popen(
                cmd,
                cwd=BACKEND_DIR,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                text=True,
                bufsize=1,
            )
        )

    in_flight: dict[int, tuple[str, str, int]] = {}
    paused_arms: set[str] = set()
    stopped_accounts: set[str] = set()
    consecutive_failures: dict[str, int] = defaultdict(int)
    observed_max_convo: dict[str, float] = {arm.arm_id: arm.reserve_prior_usd for arm in arms}
    failed_count = 0
    spend_stopped = False
    halt_all = False

    def _in_flight_reserve(account: str) -> float:
        return sum(
            observed_max_convo[arm_id]
            for arm_id, _, _ in in_flight.values()
            if arm_map[arm_id].account == account
        )

    def _pop_next_job() -> tuple[str, str, int] | None:
        nonlocal spend_stopped
        if halt_all:
            return None
        spent = compute_account_spend(ledger_dir)
        for idx, job in enumerate(pending):
            arm_id, _, _ = job
            arm = arm_map[arm_id]
            if arm_id in paused_arms or arm.account in stopped_accounts:
                continue
            if not dry_run:
                allowed = pre_dispatch_allows(
                    spent_usd=spent.get(arm.account, 0.0),
                    in_flight_reserves_usd=_in_flight_reserve(arm.account),
                    next_reserve_usd=observed_max_convo[arm_id],
                    spend_stop_usd=ACCOUNT_SPEND_STOPS[arm.account],
                )
                if not allowed:
                    stopped_accounts.add(arm.account)
                    spend_stopped = True
                    continue
            return pending.pop(idx)
        return None

    def _dispatch(wid: int) -> bool:
        job = _pop_next_job()
        if job is None:
            return False
        proc = procs[wid]
        assert proc.stdin is not None
        try:
            proc.stdin.write(json.dumps({"arm_id": job[0], "case_id": job[1], "repeat": job[2]}) + "\n")
            proc.stdin.flush()
        except BrokenPipeError:
            pending.insert(0, job)  # never sent, so another worker can take it
            return False
        in_flight[wid] = job
        return True

    sel = selectors.DefaultSelector()
    for wid, proc in enumerate(procs):
        assert proc.stdout is not None
        sel.register(proc.stdout, selectors.EVENT_READ, wid)
        _dispatch(wid)

    try:
        while in_flight:
            for key, _ in sel.select():
                wid = key.data
                proc = procs[wid]
                assert proc.stdout is not None
                line = proc.stdout.readline()
                job = in_flight.pop(wid, None)
                if not line:
                    sel.unregister(proc.stdout)
                    if job is not None:
                        # The worker died mid-conversation: record it; a rerun retries it from turn 0.
                        arm_id, case_id, repeat = job
                        T7ShardStore(run_dir, phase, worker_id=wid).append_error(
                            arm_id, case_id, repeat, "WorkerExited"
                        )
                        failed_count += 1
                        consecutive_failures[arm_id] += 1
                        if phase == "pilot" and arm_id in ("raw-gpt-oss", "pipeline-gpt-oss"):
                            halt_all = True
                        elif consecutive_failures[arm_id] >= MAX_CONSECUTIVE_FAILURES:
                            paused_arms.add(arm_id)
                    continue
                res = json.loads(line)
                arm_id = res["arm_id"]
                if res["status"] == "done":
                    consecutive_failures[arm_id] = 0
                    convo_cost = float(res.get("convo_cost_usd") or 0.0)
                    if convo_cost > observed_max_convo[arm_id]:
                        observed_max_convo[arm_id] = convo_cost
                else:
                    failed_count += 1
                    consecutive_failures[arm_id] += 1
                    if res.get("host_violation") and arm_id in ("raw-gpt-oss", "pipeline-gpt-oss"):
                        halt_all = True
                    elif phase == "pilot" and arm_id in ("raw-gpt-oss", "pipeline-gpt-oss"):
                        halt_all = True
                    elif consecutive_failures[arm_id] >= MAX_CONSECUTIVE_FAILURES:
                        paused_arms.add(arm_id)
                _dispatch(wid)
    finally:
        sel.close()
        for proc in procs:
            if proc.stdin and not proc.stdin.closed:
                try:
                    proc.stdin.close()
                except BrokenPipeError:
                    pass
        for proc in procs:
            proc.wait()

    done_now = len(store.load_all_done_keys() & set(all_jobs))
    return done_now, failed_count, len(all_jobs), spend_stopped


def _preflight_checks(run_dir: str, dry_run: bool, workers: int) -> None:
    if not 1 <= workers <= MAX_WORKERS:
        raise SystemExit(f"--workers must be 1 to {MAX_WORKERS}")
    if dry_run and os.path.realpath(run_dir).startswith(os.path.realpath(RESULTS_DIR) + os.sep):
        raise SystemExit(f"--dry-run must not write under {RESULTS_DIR}")
    if not dry_run:
        if problems := required_mode_problems():
            raise SystemExit("refusing live run: " + "; ".join(problems))
        if dirty := uncommitted_code():
            raise SystemExit("refusing live run on uncommitted code: " + "; ".join(dirty))


def _write_manifests(run_dir: str, phase: str, arms: list[ArmSpec], repeats: int, dry_run: bool) -> None:
    sim_model = DRY_RUN_MODEL if dry_run else ClaudeCliClient().model_name
    checklists_sha = hash_directory(checklists_dir_for("lay"))
    commit = _git("rev-parse", "HEAD")
    tree = _git("rev-parse", "HEAD:backend")
    started_at = datetime.now(timezone.utc).isoformat()
    store = T7ShardStore(run_dir, phase)
    for arm in arms:
        manifest = _build_arm_manifest(arm, repeats, dry_run, sim_model, checklists_sha, commit, tree)
        write_or_verify_arm_manifest(store.arm_dir(arm.arm_id), manifest, started_at)


def pilot_command(args: argparse.Namespace) -> None:
    _preflight_checks(args.run_dir, args.dry_run, args.workers)
    overrides = _parse_host_overrides(args.host_override)
    arms = _resolve_arms(overrides)
    os.makedirs(args.run_dir, exist_ok=True)
    _write_manifests(args.run_dir, "pilot", arms, repeats=1, dry_run=args.dry_run)

    # Write temporary override map for workers
    override_path = os.path.join(args.run_dir, "pilot", "pilot-hosts.json")
    os.makedirs(os.path.dirname(override_path), exist_ok=True)
    with open(override_path, "w", encoding="utf-8") as f:
        json.dump(
            {arm.arm_id: arm.primary_host.host_tag for arm in arms if arm.primary_host},
            f,
            indent=2,
        )

    done, failed, total, spend_stopped = _run_pool(
        args.run_dir, "pilot", arms, list(PILOT_CASE_IDS), repeats=1,
        workers=args.workers, dry_run=args.dry_run, locked_hosts_path=override_path,
    )
    spend = compute_account_spend(os.path.join(args.run_dir, "ledger"))
    same_day = _same_day_status(args.run_dir, "pilot")
    print(_format_summary_line(done, failed, total, spend, same_day, args.dry_run), flush=True)

    store = T7ShardStore(args.run_dir, "pilot")
    all_records = [rec for arm in arms for rec in store.load_arm(arm.arm_id)]
    ledger_entries = current_attempt_entries(store, load_ledger_entries(os.path.join(args.run_dir, "ledger")))
    gate_failures = evaluate_pilot_gates(all_records, ledger_entries)
    for arm in arms:
        if reason := store.host_violation_reason(arm.arm_id):
            gate_failures.append(f"host_violation({arm.arm_id}): {reason}")

    mean_costs: dict[str, float] = {}
    for arm in arms:
        recs = store.load_arm(arm.arm_id)
        mean_costs[arm.arm_id] = statistics.mean([r.estimated_cost_usd for r in recs]) if recs else 0.0
    rec_repeats, projections = project_repeats(spend, mean_costs, arms, ACCOUNT_SPEND_STOPS)
    print(f"pilot_projection recommended_repeats={rec_repeats} r3={projections[3]} r2={projections[2]}", flush=True)

    if gate_failures:
        for msg in gate_failures:
            print(f"PILOT_GATE_FAIL: {msg}", file=sys.stderr)
        raise SystemExit(EXIT_FAILURES)
    if spend_stopped:
        raise SystemExit(EXIT_SPEND_STOP)
    if done != total or failed:
        print(f"PILOT_INCOMPLETE: done={done} failed={failed} of={total}; hosts not locked", file=sys.stderr)
        raise SystemExit(EXIT_FAILURES)
    if done == total:
        locked_path = os.path.join(args.run_dir, "pilot", LOCKED_HOSTS_FILE)
        with open(locked_path, "w", encoding="utf-8") as f:
            json.dump(
                {arm.arm_id: arm.primary_host.host_tag for arm in arms if arm.primary_host},
                f,
                indent=2,
            )


def run_command(args: argparse.Namespace) -> None:
    _preflight_checks(args.run_dir, args.dry_run, args.workers)
    locked_path = os.path.join(args.run_dir, "pilot", LOCKED_HOSTS_FILE)
    if not os.path.exists(locked_path):
        raise SystemExit(f"Missing {locked_path}; run and pass pilot before full run.")
    with open(locked_path, encoding="utf-8") as f:
        locked_hosts = json.load(f)
    arms = _resolve_arms(locked_hosts)
    vignettes = load_all_vignettes(variant="lay")
    case_ids = [v.case_id for v in vignettes]

    os.makedirs(args.run_dir, exist_ok=True)
    _write_manifests(args.run_dir, "full", arms, repeats=args.repeats, dry_run=args.dry_run)

    done, failed, total, spend_stopped = _run_pool(
        args.run_dir, "full", arms, case_ids, repeats=args.repeats,
        workers=args.workers, dry_run=args.dry_run, locked_hosts_path=locked_path,
    )
    spend = compute_account_spend(os.path.join(args.run_dir, "ledger"))
    same_day = _same_day_status(args.run_dir, "full")
    print(_format_summary_line(done, failed, total, spend, same_day, args.dry_run), flush=True)

    if spend_stopped:
        raise SystemExit(EXIT_SPEND_STOP)
    if failed > 0 or done < total:
        raise SystemExit(EXIT_FAILURES)


def worker_command(args: argparse.Namespace) -> None:
    overrides: dict[str, str] = {}
    if args.locked_hosts and os.path.exists(args.locked_hosts):
        with open(args.locked_hosts, encoding="utf-8") as f:
            overrides = json.load(f)
    arms = {arm.arm_id: arm for arm in _resolve_arms(overrides)}
    vignettes: dict[str, Vignette] = {v.case_id: v for v in load_all_vignettes(variant="lay")}
    store = T7ShardStore(args.run_dir, args.phase, worker_id=args.worker_id)
    ledger = SpendLedger(os.path.join(args.run_dir, "ledger", f"worker-{args.worker_id}.jsonl"))

    simulator: PatientSimulatorPort = (
        FakeSimulator() if args.dry_run else AnthropicPatientSimulator(client=ClaudeCliClient())
    )
    adapters: dict[str, tuple[SystemUnderTestPort, CallRecorder | None]] = {}

    def _get_adapter(arm: ArmSpec) -> tuple[SystemUnderTestPort, CallRecorder | None]:
        if arm.arm_id in adapters:
            return adapters[arm.arm_id]
        if args.dry_run:
            pair = (_DryRunT7System(arm), None)
        else:
            model_id = resolve_model_id(arm)
            client, recorder = build_arm_client(arm, model_id, ledger)
            if arm.kind == "pipeline":
                os.environ["LLM_TIMEOUT_SECONDS"] = str(T7_TIMEOUT_SECONDS)
                live = LiveLLMAgentAdapter(graph_rag_provider="off", client=client)
                pair = (RecordingSystemAdapter(live, recorder), recorder)
            else:
                pair = (RawModelAdapter(client), recorder)
        adapters[arm.arm_id] = pair
        return pair

    for raw_line in sys.stdin:
        raw_line = raw_line.strip()
        if not raw_line:
            continue
        job = json.loads(raw_line)
        arm_id, case_id, repeat = job["arm_id"], job["case_id"], int(job["repeat"])
        arm = arms[arm_id]
        vignette = vignettes[case_id]
        system, recorder = _get_adapter(arm)
        if recorder is not None:
            recorder.reset_conversation()
            recorder.set_context(case_id, repeat)

        conv_id = f"t7:{args.phase}:{arm_id}:{case_id}:{repeat}"
        try:
            transcript = run_vignette_conversation(vignette, simulator, system, conv_id)
        except HostMismatchError as err:
            store.write_host_violation(arm_id, str(err))
            store.append_error(arm_id, case_id, repeat, type(err).__name__)
            print(
                json.dumps(
                    {
                        "status": "error",
                        "arm_id": arm_id,
                        "case_id": case_id,
                        "repeat": repeat,
                        "error_type": type(err).__name__,
                        "host_violation": True,
                    }
                ),
                flush=True,
            )
            continue
        except Exception as err:
            store.append_error(arm_id, case_id, repeat, type(err).__name__)
            print(
                json.dumps(
                    {
                        "status": "error",
                        "arm_id": arm_id,
                        "case_id": case_id,
                        "repeat": repeat,
                        "error_type": type(err).__name__,
                        "host_violation": False,
                    }
                ),
                flush=True,
            )
            continue

        row = score_vignette(vignette, transcript)
        summary = (
            recorder.conversation_summary()
            if recorder is not None
            else {
                "prompt_tokens": 0,
                "completion_tokens": 0,
                "reasoning_tokens": 0,
                "estimated_cost_usd": 0.0,
                "provider_cost_usd": None,
                "call_latencies_seconds": [],
                "total_latency_seconds": 0.0,
            }
        )
        record = T7CheckpointRecord(
            status="done",
            arm_id=arm_id,
            variant="lay",
            case_id=case_id,
            repeat=repeat,
            completed_at=datetime.now(timezone.utc).isoformat(),
            confusion_row=asdict(row),
            parse_status=transcript.parse_status,
            severity_line_was_last=transcript.severity_line_was_last,
            invalid_severity_coerced=transcript.invalid_severity_coerced,
            output_limit_reached=transcript.output_limit_reached,
            final_reasoning=transcript.final_reasoning,
            prompt_tokens=summary["prompt_tokens"],
            completion_tokens=summary["completion_tokens"],
            reasoning_tokens=summary["reasoning_tokens"],
            estimated_cost_usd=summary["estimated_cost_usd"],
            provider_cost_usd=summary["provider_cost_usd"],
            total_latency_seconds=summary["total_latency_seconds"],
            call_latencies_seconds=summary["call_latencies_seconds"],
            transcript=[
                {
                    "turn_index": t.turn_index,
                    "patient_message": t.patient_message,
                    "system_response": t.system_response,
                    "graph_context_matched": t.graph_context_matched,
                    "cap_reached": t.cap_reached,
                    "tokens_used": t.tokens_used,
                    "complaint_name": t.complaint_name,
                    "surfaced_red_flag_indicators": t.surfaced_red_flag_indicators,
                    "surfaced_followup_questions": t.surfaced_followup_questions,
                    "parse_status": t.parse_status,
                    "severity_line_was_last": t.severity_line_was_last,
                    "invalid_severity_coerced": t.invalid_severity_coerced,
                    "output_limit_reached": t.output_limit_reached,
                }
                for t in transcript.turns
            ],
        )
        store.append_done(record)
        print(
            json.dumps(
                {
                    "status": "done",
                    "arm_id": arm_id,
                    "case_id": case_id,
                    "repeat": repeat,
                    "convo_cost_usd": summary["estimated_cost_usd"],
                    "host_violation": False,
                }
            ),
            flush=True,
        )


def _percentile(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, int(round((p / 100.0) * (len(ordered) - 1)))))
    return ordered[idx]


def generate_report(run_dir: str, out_path: str, repeats: int | None = None) -> None:
    store = T7ShardStore(run_dir, "full")
    for arm in T7_ARMS:
        if reason := store.host_violation_reason(arm.arm_id):
            raise SystemExit(f"no report: host violation on {arm.arm_id}: {reason}. Run reset-arm for it in this run directory (keeps the spend ledger), then rerun.")

    manifests = {arm.arm_id: read_arm_manifest(store.arm_dir(arm.arm_id)) for arm in T7_ARMS}
    inferred_repeats = repeats
    if inferred_repeats is None:
        for m in manifests.values():
            if m and m.get("repeats"):
                inferred_repeats = int(m["repeats"])
                break
    planned_repeats = inferred_repeats or 3

    vignettes = load_all_vignettes(variant="lay")
    all_case_ids = [v.case_id for v in vignettes]
    emergent_ids = frozenset(v.case_id for v in vignettes if v.gold_severity == "emergent")
    non_emergent_ids = [v.case_id for v in vignettes if v.gold_severity != "emergent"]

    records_by_arm = {arm.arm_id: store.load_arm(arm.arm_id) for arm in T7_ARMS}
    missing: list[tuple[str, str, int]] = []
    for arm in T7_ARMS:
        present = {(r.case_id, r.repeat) for r in records_by_arm[arm.arm_id]}
        for cid in all_case_ids:
            for rep in range(planned_repeats):
                if (cid, rep) not in present:
                    missing.append((arm.arm_id, cid, rep))

    is_dry = any(m and m.get("model_id") == DRY_RUN_MODEL for m in manifests.values())
    same_day = _same_day_status(run_dir, "full")
    ledger_entries = load_ledger_entries(os.path.join(run_dir, "ledger"))
    ledger_limit_hits = defaultdict(int)
    for entry in ledger_entries:
        if entry.get("status") == "settled" and entry.get("output_limit_reached"):
            ledger_limit_hits[entry["arm_id"]] += 1

    lines: list[str] = ["# T7 Report: MediCoord Pipeline vs. Standalone Models", ""]
    if is_dry:
        lines += ["**DRY RUN: synthetic stand-in outputs — not a measurement.**", ""]
    if same_day != "ok":
        lines += [f"**WARNING: Same-day check triggered ({same_day}).**", ""]

    lines += [
        f"- Planned design: 27 Ontario CTAS lay vignettes (16 emergent, 11 non-emergent) × {planned_repeats} repeats.",
        "- Primary contrast: emergent under-triage (unclassified counted as under-triage), pipeline minus raw model.",
        "- Multiple comparisons: Bonferroni-widened 99.17% paired percentile bootstrap intervals (50,000 resamples, seed 20261107) determine verdicts, with unadjusted 95% intervals shown alongside. With n=16 emergent vignettes, this adjustment is approximate.",
        "- Facility claims: dropped for T7 because `LiveLLMAgentAdapter` passes no coordinates, `LLMAgent` forbids naming facilities without location, all 27 lay checklists contain zero named facilities, and raw models receive no facility data. Full transcripts are retained in shard checkpoints for optional post-hoc inspection.",
        "- Pipeline eval-vs-production note: `pipeline-gpt-oss` applies `max_tokens=8192` in the eval-only OpenRouter client (production OpenAI/Groq clients send no output token limit); any `output_limit_reached` hit is reported below.",
        "- Scope caveat: T7 tests affordable small and mid-tier models, not top frontier tiers. `gpt-6-luna` and `gpt-5.4-mini-2026-03-17` share one vendor; the patient simulator (`claude-haiku-4-5`) shares a model family with `claude-haiku-5-5`.",
        "",
    ]

    if missing:
        lines += [
            "## Run Status: INCOMPLETE",
            "",
            f"Missing {len(missing)} planned conversation(s). No Win/Loss/Inconclusive verdicts are emitted until all 7 arms are complete.",
            "",
            "| Arm | Case | Repeat |",
            "|---|---|---:|",
            *(f"| {a} | {c} | {r} |" for a, c, r in missing[:100]),
        ]
        if len(missing) > 100:
            lines.append(f"\n... and {len(missing) - 100} more missing entries.")
        lines.append("")
    else:
        rows_by_arm: dict[str, dict[str, list[dict]]] = {}
        for arm in T7_ARMS:
            grouped: dict[str, list[dict]] = defaultdict(list)
            for rec in records_by_arm[arm.arm_id]:
                grouped[rec.case_id].append(rec.confusion_row)
            rows_by_arm[arm.arm_id] = grouped

        # Mechanistic anchor first: pipeline-gpt-oss vs raw-gpt-oss
        raw_order = ["raw-gpt-oss"] + [a.arm_id for a in T7_ARMS if a.kind == "raw" and a.arm_id != "raw-gpt-oss"]
        lines += [
            "## Primary Comparison: Emergent Under-Triage (n=16)",
            "",
            "| Comparison | Pipeline | Raw | Diff | 99.17% CI (Verdict) | 95% CI | McNemar p | Verdict |",
            "|---|---:|---:|---:|---|---|---:|---|",
        ]
        for raw_id in raw_order:
            comp_adj = compare_entry_groups(
                rows_by_arm["pipeline-gpt-oss"],
                rows_by_arm[raw_id],
                variant="lay",
                leg_a="pipeline-gpt-oss",
                leg_b=raw_id,
                excluded_case_ids=frozenset(),
                seed=BOOTSTRAP_SEED,
                gold_filter=frozenset({"emergent"}),
                count_unclassified_as_under_triage=True,
                confidence=T7_BONFERRONI_CONFIDENCE,
                resamples=T7_BOOTSTRAP_RESAMPLES,
                expected_case_ids=frozenset(all_case_ids),
                expected_repeats=planned_repeats,
            )
            comp_95 = compare_entry_groups(
                rows_by_arm["pipeline-gpt-oss"],
                rows_by_arm[raw_id],
                variant="lay",
                leg_a="pipeline-gpt-oss",
                leg_b=raw_id,
                excluded_case_ids=frozenset(),
                seed=BOOTSTRAP_SEED,
                gold_filter=frozenset({"emergent"}),
                count_unclassified_as_under_triage=True,
                confidence=0.95,
                resamples=T7_BOOTSTRAP_RESAMPLES,
                expected_case_ids=frozenset(all_case_ids),
                expected_repeats=planned_repeats,
            )
            b_adj = comp_adj.under_triage.bootstrap
            b_95 = comp_95.under_triage.bootstrap
            verdict = verdict_from_interval(b_adj.low, b_adj.high)
            label = f"pipeline vs {raw_id}" + (" (anchor)" if raw_id == "raw-gpt-oss" else "")
            mcn_p = f"{comp_adj.under_triage.mcnemar.p_value:.4f}" if comp_adj.under_triage.mcnemar else "n/a"
            lines.append(
                f"| {label} | {comp_adj.under_triage.rate_a:.3f} | {comp_adj.under_triage.rate_b:.3f} | "
                f"{b_adj.diff:+.3f} | [{b_adj.low:+.3f}, {b_adj.high:+.3f}] | "
                f"[{b_95.low:+.3f}, {b_95.high:+.3f}] | {mcn_p} | {verdict} |"
            )
        lines.append("")

    # Secondary measures & diagnostics table (always printed for completed records)
    lines += [
        "## Per-Arm Secondary Measures & Diagnostics",
        "",
        "| Arm | Done | Accuracy | Over-Triage (11) | False Emergent (11) | No-Sev (exh/mal) | Not-Last | Coerced (all/em) | Output-Limit (conv/ledger) | Turns (mean/med) | Tokens (in/out/reas) | Est USD total/mean (OR USD) | Turn Lat p50/p95 s | Convo Lat p50/p95 s |",
        "|---|---:|---:|---:|---:|---|---:|---|---|---|---:|---:|---|---|",
    ]
    affected_limits: list[str] = []
    for arm in T7_ARMS:
        recs = records_by_arm[arm.arm_id]
        grouped = defaultdict(list)
        for r in recs:
            grouped[r.case_id].append(r.confusion_row)
        acc = (
            sum(1 for r in recs if r.confusion_row["correct"]) / len(recs) if recs else 0.0
        )
        ot = over_triage_summary(grouped, non_emergent_ids)
        exh = sum(1 for r in recs if r.parse_status == "exhausted")
        mal = sum(1 for r in recs if r.parse_status == "malformed")
        not_last = sum(1 for r in recs if r.severity_line_was_last is False)
        coerced_all = sum(1 for r in recs if r.invalid_severity_coerced)
        coerced_em = sum(
            1 for r in recs if r.invalid_severity_coerced and r.case_id in emergent_ids
        )
        limit_conv = sum(1 for r in recs if r.output_limit_reached)
        for r in recs:
            if r.output_limit_reached:
                affected_limits.append(f"{arm.arm_id}({r.case_id}, rep={r.repeat})")
        classified_turns = [len(r.transcript) for r in recs if r.confusion_row["predicted"] is not None]
        mean_turns = statistics.mean(classified_turns) if classified_turns else 0.0
        med_turns = statistics.median(classified_turns) if classified_turns else 0.0
        mean_in = statistics.mean([r.prompt_tokens for r in recs]) if recs else 0.0
        mean_out = statistics.mean([r.completion_tokens for r in recs]) if recs else 0.0
        mean_reas = statistics.mean([r.reasoning_tokens for r in recs]) if recs else 0.0
        est_usd = sum(r.estimated_cost_usd for r in recs)
        mean_usd = est_usd / len(recs) if recs else 0.0
        or_costs = [r.provider_cost_usd for r in recs if r.provider_cost_usd is not None]
        or_usd_str = f"{sum(or_costs):.4f}" if or_costs else "n/a"
        turn_lats = [lat for r in recs for lat in r.call_latencies_seconds]
        convo_lats = [r.total_latency_seconds for r in recs]
        lines.append(
            f"| {arm.arm_id} | {len(recs)} | {acc:.3f} | {ot.over_triage_rate:.3f} | {ot.false_emergent_rate:.3f} | "
            f"{exh + mal} ({exh}/{mal}) | {not_last} | {coerced_all}/{coerced_em} | "
            f"{limit_conv}/{ledger_limit_hits[arm.arm_id]} | {mean_turns:.2f}/{med_turns:.1f} | "
            f"{mean_in:.0f}/{mean_out:.0f}/{mean_reas:.0f} | ${est_usd:.4f}/${mean_usd:.4f} ({or_usd_str}) | "
            f"{_percentile(turn_lats, 50):.2f}/{_percentile(turn_lats, 95):.2f} | "
            f"{_percentile(convo_lats, 50):.2f}/{_percentile(convo_lats, 95):.2f} |"
        )
    if affected_limits:
        lines += ["", "**Output-limit affected conversations:** " + ", ".join(affected_limits)]
    lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def report_command(args: argparse.Namespace) -> None:
    generate_report(args.run_dir, args.out, repeats=args.repeats)
    print(f"wrote {args.out}", flush=True)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="T7 raw-vs-pipeline comparison harness.")
    subs = parser.add_subparsers(dest="command", required=True)

    p_pilot = subs.add_parser("pilot")
    p_pilot.add_argument("--run-dir", required=True)
    p_pilot.add_argument("--workers", type=int, default=MAX_WORKERS)
    p_pilot.add_argument("--dry-run", action="store_true")
    p_pilot.add_argument("--host-override", action="append", default=[])

    p_run = subs.add_parser("run")
    p_run.add_argument("--run-dir", required=True)
    p_run.add_argument("--repeats", type=int, choices=(2, 3), required=True)
    p_run.add_argument("--workers", type=int, default=MAX_WORKERS)
    p_run.add_argument("--dry-run", action="store_true")

    p_worker = subs.add_parser("worker")
    p_worker.add_argument("--run-dir", required=True)
    p_worker.add_argument("--phase", choices=("pilot", "full"), required=True)
    p_worker.add_argument("--worker-id", type=int, required=True)
    p_worker.add_argument("--dry-run", action="store_true")
    p_worker.add_argument("--locked-hosts", default=None)

    p_reset = subs.add_parser("reset-arm")
    p_reset.add_argument("--run-dir", required=True)
    p_reset.add_argument("--phase", choices=("pilot", "full"), required=True)
    p_reset.add_argument("--arm", required=True)

    p_report = subs.add_parser("report")
    p_report.add_argument("--run-dir", required=True)
    p_report.add_argument("--out", required=True)
    p_report.add_argument("--repeats", type=int, choices=(2, 3), default=None)

    return parser


COMMANDS = {
    "pilot": pilot_command,
    "run": run_command,
    "worker": worker_command,
    "report": report_command,
    "reset-arm": reset_arm_command,
}


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(argv)
    try:
        COMMANDS[args.command](args)
    except (ManifestMismatch, ValueError) as error:
        if argv is not None:
            raise
        raise SystemExit(str(error)) from error


if __name__ == "__main__":
    main()
```

- [ ] **Step 4: Run tests to verify they pass**

Run from `backend/`:
```bash
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_resilience.py tests/test_t7_cli.py -v
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/test_t7_eval_primitives.py tests/test_t7_scoring.py tests/test_t7_arms.py tests/test_t7_clients.py tests/test_t7_spend.py tests/test_t7_raw_adapter.py tests/test_t7_resilience.py tests/test_t7_cli.py -v
/home/niki/Documents/workenv/pydev/bin/python -m pytest tests/ -q
```
Expected: All T7 unit tests and the entire existing backend test suite PASS with zero network calls.

- [ ] **Step 5: Commit**

```bash
git add backend/scripts/symptom_eval/t7_cli.py backend/tests/test_t7_resilience.py backend/tests/test_t7_cli.py
git commit -m "feat(eval): add T7 resumable parallel CLI, pilot gate, and report generator"
```

**What done looks like:** `pilot --dry-run`, `run --dry-run --workers 6`, resume without duplicate calls, `report`, pilot output-limit gate, incomplete-run verdict suppression, and retry/checkpoint round-trip tests all pass. An incomplete pilot exits with a failure and locks no hosts, a dead worker is recorded as a failed conversation, and `reset-arm` retries one arm without resetting the spend ledger.

---

## Owner-Gated Steps (Do Not Run During Implementation)

**Retrying one arm (host violation, fallback host, raised output cap, interrupted pilot):** never start a new run directory, because the spend ledger lives in it. Run `t7_cli reset-arm --run-dir <dir> --phase pilot|full --arm <arm_id>`; the arm's results move to `<dir>/rejected/<phase>/`, the ledger is untouched, and resetting a pilot arm removes the locked hosts so the pilot must pass again. Then rerun the same pilot or run command (a fallback host needs `--host-override <arm_id>=<tag>`, repeated on every later pilot call). In the full run the hosts stay locked: a reset arm reruns on the same host.

The executor must stop after Task 6 is committed and verified with zero-network tests. The following steps require live production checks, provider credentials via Doppler, and explicit owner approval:

1. **PENDING Live Check 4a (Production Guard Settings):** Inspect live Railway/Doppler production config and verify `GRAPH_RAG_PROVIDER=off`, `RED_FLAG_FLOOR_MODE=shadow`, `EMERGENCY_MISMATCH_MODE=shadow`, and `GROUNDEDNESS_GUARD_MODE=enforce`.
2. **PENDING Live Check 4b (Anthropic Account Sharing):** Confirm whether production shares the same Anthropic account; if shared, reserve sufficient credit for production before any paid T7 test.
3. **Approval Gate 1 (Paid Pilot):** Present the 21-conversation pilot cost estimate (~$0.15 across all three accounts), spend stops (`openai: $4.50`, `anthropic: $2.00`, `openrouter: $3.00`), and results of checks 4a/4b to the owner for explicit approval.
4. **Run Paid Pilot (detached, from `backend/` with Doppler):**
   ```bash
   nohup doppler run --config eval -- /home/niki/Documents/workenv/pydev/bin/python \
     -m scripts.symptom_eval.t7_cli pilot \
     --run-dir scripts/symptom_eval/results/2026-11-30-t7 \
     --workers 6 > /tmp/t7-pilot.log 2>&1 &
   ```
   Verify: 3/3 valid classifications per arm, zero `output_limit_reached` hits, locked hosts written to `pilot/locked-hosts.json`, 6-worker concurrency + interrupt/resume test, and ledger totals reconciled against live provider dashboards. If `baidu/fp8` or `mistral/zdr` fails, re-pilot that arm with `--host-override`; if `deepinfra/bf16` fails for either `gpt-oss` arm, stop.
5. **Approval Gate 2 (Full Paid Run):** Present the updated repeat-count projection (`R=3` vs `R=2`), locked hosts, pilot spend, and spend stops to the owner for explicit approval.
6. **Run Full Paid Comparison (same day, detached, from `backend/` with Doppler):**
   ```bash
   nohup doppler run --config eval -- /home/niki/Documents/workenv/pydev/bin/python \
     -m scripts.symptom_eval.t7_cli run \
     --run-dir scripts/symptom_eval/results/2026-11-30-t7 \
     --repeats <2|3> --workers 6 > /tmp/t7-full.log 2>&1 &
   ```
7. **Generate T7 Report:**
   ```bash
   /home/niki/Documents/workenv/pydev/bin/python \
     -m scripts.symptom_eval.t7_cli report \
     --run-dir scripts/symptom_eval/results/2026-11-30-t7 \
     --out docs/evals/2026-11-30-t7-report.md
   ```

---

## Assumptions Recorded

1. **Worker IPC model:** The spec specifies a 6-worker process pool (`worker` subcommand) with dynamic pre-dispatch spend gating and round-robin cross-arm scheduling. Persistent `worker` child processes communicating via JSON-line stdin/stdout satisfy process isolation (`os.environ`, `RetryBudget`, `ClaudeCliClient` temp dirs), exact dynamic spend gating in the coordinator, and per-arm `MAX_CONSECUTIVE_FAILURES = 3` pausing without lock contention.
2. **Pre-call prompt token estimate:** `CallRecorder` uses a pure-Python conservative heuristic (`sum(len(m.content)) // 3 + 200`) to avoid adding new tokenizer dependencies while bounding the pre-call reserve with each arm's finite `max_output_tokens`.
3. **Response metadata without touching `backend/llm/base.py`:** `T7LLMResponse(LLMResponse)` subclasses `LLMResponse` inside `t7_clients.py` to carry `provider`, `provider_cost_usd`, and `reasoning_tokens` cleanly to `CallRecorder` while leaving `backend/llm/base.py` untouched.
4. **Anthropic SDK `extra_body`:** `DirectAnthropicClient` passes `thinking` and `output_config` via `extra_body` to `AsyncAnthropic.messages.create(...)`; live acceptance on `anthropic==0.40.*` is verified in the pilot (Spec Section 11).

## Spec Problems Found

- **Host violation and "re-run on a clean directory" (fixed in this plan).** The spec asks for a clean directory after a host violation, but also keeps the spend ledger inside the run directory, shared by pilot and full run. A new run directory would reset the spend stops. The plan reads "clean directory" as a clean arm directory (`reset-arm`) inside the same run directory.

No blocking spec problems were found. One minor implementation detail was resolved cleanly without changing spec behavior:
- `backend/llm/base.py`'s `LLMResponse` does not include `provider`, `provider_cost_usd`, or `reasoning_tokens`, and the spec forbids modifying `backend/llm/`. Task 4 resolves this by defining `T7LLMResponse(LLMResponse)` in `backend/scripts/symptom_eval/t7_clients.py`.
