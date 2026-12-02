# T7 Design Spec: Raw Models vs. the MediCoord Pipeline

**Date:** 2026-11-30  
**Branch:** `feat/t7-frontier-comparison` (existing base approved by owner)  
**Status:** Approved by the owner 2026-11-30; Section 10 decisions recorded 2026-11-30 (pre-pilot production checks in Section 10 Decision 4 still PENDING; no implementation or paid calls executed)

---

## 1. Scope and Goal

T7 measures how the real MediCoord triage pipeline (running on `openai/gpt-oss-120b` with legacy follow-up style) compares against six standalone ("raw") small and mid-tier models on the same 27 Ontario CTAS lay-wording vignettes played as multi-turn simulated-patient conversations.

**What T7 can and cannot show:** T7 compares the pipeline against affordable closed and open-weight models selected for budget. It does **not** test top frontier models; a pipeline win does not generalize to frontier tiers. `gpt-6-luna` and `gpt-5.4-mini-2026-03-17` share one vendor and are not independent vendor data points. The patient simulator is `claude-haiku-4-5` via the local Claude CLI (`backend/scripts/symptom_eval/claude_cli_client.py:13`), which shares a model family with the `claude-haiku-5-5` arm (noted as a limitation, not a blocker).

Owner-approved T7 decisions (model list, host pins/fallbacks, spend stops, repeat-count rule, legacy wording, Claude CLI simulator, same-day execution, detached resumable CLI) and the 2026-11-30 design decisions in Section 10 (99.17% Bonferroni-widened intervals with 95% alongside as an approximate adjustment, raw-model instruction with 5th-reply parity, dropping facility claims, pilot exclusion from scores with cost counted toward spend stops, and the pre-pilot production check rule) are recorded and preserved. The two live production checks in Section 10 Decision 4 remain **PENDING** before any paid test.

---

## 2. Dataset Verification

Direct inspection of `backend/triage/resources/eval_vignettes_ontario_ctas.json` (mapped via `CTAS_TO_APP_SEVERITY` in `backend/scripts/reconcile_ctas_data.py:96-102`) and all 27 files in `backend/scripts/symptom_eval/checklists_lay/*.json` confirms:

| Gold severity | CTAS arrival level | Case count | Case IDs | Conversations (3 repeats / 2 repeats) |
|---|---|---:|---|---|
| `emergent` | 1 (8 cases) + 2 (8 cases) | 16 | `1, 2, 3, 5, 9, 10a, 10b, 10c, 11, 15, 17, 18, 20, 21, 22, 23` | 48 / 32 |
| `urgent` | 3 | 6 | `4, 6, 7, 13, 14, 19` | 18 / 12 |
| `moderate` | 4 | 4 | `8, 12, 24, 25` | 12 / 8 |
| `routine` | 5 | 1 | `16` | 3 / 2 |
| **Total** | — | **27** | — | **81 / 54** |

- **Pairing exclusions:** `0` of 27 lay checklist files set `excluded_from_pairing`. All 27 cases (16 emergent, 11 non-emergent) are included.
- **Locations / named facilities in vignettes:** `0` of 27 lay checklists mention any address, city, or named facility (Case 23 mentions only a generic "urgent care clinic").

---

## 3. Facility Claims: Drop for T7

**Decision (Approved 2026-11-30; Section 10 Decision 3):** Drop the facility-claims secondary measure for T7 and state why in the T7 report.

**Code evidence:**
1. `LiveLLMAgentAdapter.respond()` (`backend/scripts/symptom_eval/system_under_test.py:80-81`) calls `LLMAgent.respond()` without passing `lat` or `lng` (both default to `None` in `backend/services/llm_agent.py:335-336`).
2. When `lat is None or lng is None`, `LLMAgent._handle_triage()` sets `needs_location = False` and `recommended_facility = None` (`backend/services/llm_agent.py:579-584`).
3. Both the pipeline system prompt (`backend/llm/prompts.py:57`) and the Pass-2 grounding instruction (`backend/services/llm_agent.py:210-218`) explicitly forbid naming any medical facility when no location is available. `check_facility_groundedness()` returns `{"grounded": None, "facility_name": None}` (`backend/services/triage_eval.py:37-38`), and `backend/scripts/symptom_eval/invariant_cli.py:107-108` records the same limitation.
4. None of the 27 lay checklists contain location data, and raw models receive neither location nor facility lists.

**Why not inject a synthetic Toronto coordinate?** Passing `DOWNTOWN_TORONTO` (`backend/config.py:9`) to the pipeline arm would alter the evaluated pipeline path, require live facility/routing state in eval, and still leave raw models with no facility data (making raw facility claims unsupported almost by construction). Furthermore, `backend/services/geocode.py:58-60` only calls Geoapify `/v1/geocode/search` (with `LOOKUP_MIN_CONFIDENCE_PERCENT=70` and GTA bounding box `(-80.2, 43.4, -78.8, 44.1)` in `backend/config.py:201,231`); no Geoapify Places search integration exists.

**Retained option:** Every full transcript is stored in the T7 checkpoints, allowing post-hoc manual inspection if any arm unexpectedly names a facility. A dedicated location-enabled facility-grounding eval can be scoped later as a separate task.

---

## 4. Architecture and Approaches

### Approaches Considered

1. **Dedicated T7 eval runner and eval-only raw clients under `backend/scripts/symptom_eval/` (Recommended).**
   - Production `backend/llm/` clients (`OpenAIClient`, `AnthropicClient`) and `LLMAgent` remain untouched, guaranteeing zero drift in production code or pipeline behavior.
   - Direct OpenAI, direct Anthropic, and direct OpenRouter (`https://openrouter.ai/api/v1`) share one eval-only client layer, one retry wrapper (`RetryingLLMClient`), one process-pool coordinator, one per-shard checkpoint store, and one per-call spend ledger.
   - Trade-off: Adds ~4 focused files under `backend/scripts/symptom_eval/` instead of reusing `cli.py`.
2. **Extend production `backend/llm/openai_client.py` and `backend/llm/anthropic_client.py` and run via `cli.py run-ablation` (Rejected).**
   - Mixes eval-only OpenRouter routing flags and raw-model reasoning parameters into production serving code. `OpenAIClient` reads `OPENAI_MODEL` and `OPENAI_BASE_URL` from process environment (`backend/llm/openai_client.py:20,30`), causing collisions between direct OpenAI and OpenRouter arms unless isolated. `cli.py` is strictly sequential and lacks per-account spend stops.
3. **Route OpenRouter arms through local OmniRoute (`localhost:20128/v1`) as `invariant_cli.py:86-88` does, and direct arms directly (Rejected).**
   - OmniRoute strips the `provider` field from HTTP responses (`backend/scripts/symptom_eval/invariant_cli.py:221-223`), can cache or compress requests (`invariant_cli.py:169,182`), and splits spend tracking between SQLite (OpenRouter) and in-process accounting (direct), violating the requirement that direct and OpenRouter paths behave identically. Calling OpenRouter directly unifies host verification, retries, and spend accounting across all 7 arms.

### Component Layout

All new code lives under `backend/scripts/symptom_eval/` (eval-only), with minimal additive hooks in five existing eval files, `.env.example`, and unit tests under `backend/tests/`:

| File | Responsibility | Change type |
|---|---|---|
| `backend/scripts/symptom_eval/t7_arms.py` | Frozen registry of the 7 arms (arm ID, account, env var for model ID, primary/fallback host pins, reasoning config, `max_output_tokens`, list prices), arm manifest dataclass, and manifest hash/verify helpers. | New |
| `backend/scripts/symptom_eval/t7_clients.py` | Eval-only clients (`DirectOpenAIClient`, `DirectAnthropicClient`, `DirectOpenRouterClient`) implementing `BaseLLMClient`, a `CallRecorder` wrapper (placed inside `RetryingLLMClient` so every attempt is logged), and a thin `RecordingSystemAdapter(SystemUnderTestPort)` wrapper around `LiveLLMAgentAdapter`. Every client enforces its arm's `max_output_tokens` (`max_completion_tokens` on direct OpenAI, `max_tokens` on direct Anthropic and on all OpenRouter raw + pipeline calls; `DirectAnthropicClient` maps `stop_reason == "max_tokens"` to `finish_reason = "length"`). `CallRecorder` writes a pre-call cost reserve to the ledger before sending, settles it with real usage on response (or retains the reserve on timeout/error with no usage), captures per-call input/output/reasoning tokens, `finish_reason`, `output_limit_reached = (finish_reason == "length")`, wall-clock latency, OpenRouter `provider`, and OpenRouter `usage.cost`, and inspects raw `triage_response` tool-call `severity` values against `VALID_SEVERITIES` to detect pipeline invalid-severity coercion. `RecordingSystemAdapter` resets `CallRecorder`'s per-turn accumulator before `LiveLLMAgentAdapter.respond()` and copies `invalid_severity_coerced` and `output_limit_reached` (aggregated across all Pass 1 / Pass 2 calls in that turn) onto the returned `SystemTurnResult`. `DirectOpenRouterClient` mirrors `OpenAIClient`'s tool/stop/force_tool support (`backend/llm/openai_client.py:37-101`) so it serves both raw OpenRouter arms and the pipeline arm without modifying production `backend/llm/` clients or `LLMAgent`. | New |
| `backend/scripts/symptom_eval/raw_adapter.py` | `RawModelAdapter(SystemUnderTestPort)`: raw neutral instruction, 5th-reply forced-classification instruction matching `TRIAGE_MAX_FOLLOWUPS`, full history forwarding, no tools, strict `SEVERITY:` parser, and per-turn `SystemTurnResult` reporting (`conversation_ended=True` on terminal `valid`, `malformed`, or 5th-reply `exhausted` replies, plus `parse_status`, `severity_line_was_last`, `invalid_severity_coerced=False`, and `output_limit_reached`). | New |
| `backend/scripts/symptom_eval/t7_cli.py` | CLI composition root (`pilot`, `run`, `worker`, `report`), 6-worker process pool with round-robin cross-arm scheduling, T7's own per-shard checkpoint record (`T7CheckpointRecord`) and store (`T7ShardStore`) writing `<run-dir>/{pilot,full}/<arm_id>/shard-<id>.jsonl` (`backend/scripts/symptom_eval/ablation.py`'s `CheckpointStore` is not reused and remains untouched), shared per-call spend ledger, spend-stop gate, completeness gate (refusing verdicts until every arm has every planned `(case_id, repeat)`), and markdown report generator reading all metrics and diagnostics from persisted `T7CheckpointRecord` entries. | New |
| `backend/scripts/symptom_eval/system_under_test.py` | Add five backward-compatible fields with defaults on `SystemTurnResult` (`system_under_test.py:23-33`): `conversation_ended: bool = False`, `parse_status: str | None = None`, `severity_line_was_last: bool | None = None`, `invalid_severity_coerced: bool = False`, and `output_limit_reached: bool = False`; and add optional `client: BaseLLMClient | None = None` parameter to `LiveLLMAgentAdapter.__init__()` (`system_under_test.py:69-78`, default `None` preserves existing behavior) so T7 can inject `InstrumentedLLMClient(RetryingLLMClient(CallRecorder(DirectOpenRouterClient(...))))` without modifying `LLMAgent` (which only exposes summed `tokens_used` at `services/llm_agent.py:423-424`) and without `OPENAI_BASE_URL`/`OPENAI_MODEL` env collisions. | Small additive edit |
| `backend/scripts/symptom_eval/domain.py` | Add four backward-compatible fields with defaults (`parse_status: str | None = None`, `severity_line_was_last: bool | None = None`, `invalid_severity_coerced: bool = False`, `output_limit_reached: bool = False`) to both `ConversationTurn` (`domain.py:33-43`) and `VignetteTranscript` (`domain.py:46-59`) so report diagnostics survive the conversation loop cleanly with zero impact on existing evals. | Small additive edit |
| `backend/scripts/symptom_eval/conversation_runner.py` | Update `run_vignette_conversation()` (`conversation_runner.py:17-56`) to stop immediately when `result.severity is not None or result.conversation_ended` (before calling `simulator.reply()`), copy `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, and `output_limit_reached` from each `SystemTurnResult` onto `ConversationTurn`, and aggregate them onto `VignetteTranscript`. With `conversation_ended` defaulting to `False`, existing evals keep their exact `MAX_TURNS = 8` loop behavior. | Small additive edit |
| `backend/scripts/symptom_eval/paired_stats.py` | Add optional `confidence: float = 0.95` parameter to `paired_bootstrap_diff()` (`paired_stats.py:52-69`, currently hardcoded to `0.025 / 0.975` at line 15). Default behavior unchanged. | Small additive edit |
| `backend/scripts/symptom_eval/compare_legs.py` | Extract pure `compare_entry_groups(rows_a, rows_b, ...)` called by both `compare_legs()` (`compare_legs.py:67-108`) and `t7_cli.py report` (avoiding merged temp files), with optional `gold_filter`, `count_unclassified_as_under_triage`, `confidence`, and `expected_case_ids`/`expected_repeats` completeness validation (closing `compare_legs.py:77-82`'s partial-intersection behavior for T7), plus an over-triage helper over non-emergent cases. Default `compare_legs()` behavior unchanged. | Small additive edit |
| `.env.example` | Document non-secret T7 model-ID environment variable names (per `.AGENTS.md:109`). | Small additive edit |

---

## 5. Raw-Model Protocol and Severity Parsing

### Why No Tool Calling on Raw Arms

Two verified constraints rule out forcing tool calls across raw arms:
1. OpenAI specifies `gpt-6-luna` on Chat Completions supports function calling only with reasoning disabled, while T7 requires `medium` reasoning.
2. OpenRouter's `baidu/fp8` endpoint for `deepseek/deepseek-v4.1-flash` does not support forced tool choice (`required: false`; source: OpenRouter endpoints API, `https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash/endpoints`, checked 2026-11-30).

Using plain text with an explicit terminal `SEVERITY:` line gives all six raw models an identical, tool-free interface at their approved reasoning levels.

### Approved Raw-Model Instruction Text

The four severity definitions are copied verbatim from `backend/llm/prompts.py:24-29` so raw and pipeline arms share the exact rubric and never use severity synonyms (`.AGENTS.md:30`). Pipeline-specific mechanics (MediCoord persona, Toronto reference, 4-criteria checklist gate, explicit emergency-bypass clause, minimum-turn gate, facility rules) are omitted:

```text
You are triaging a patient based on their symptoms. Classify their urgency using exactly one of these four severity levels:
- routine   — non-urgent, can wait days (minor cold, routine check-up)
- moderate  — should be seen within hours (persistent fever, mild injury)
- urgent    — needs care within 1-2 hours (high fever in child, moderate pain)
- emergent  — immediate emergency care needed (chest pain, difficulty breathing, stroke signs, severe bleeding)

You may ask focused follow-up questions before deciding, up to 4 follow-up turns, or decide right away if you have enough information.
Do not diagnose a medical condition or recommend medications, treatments, or home remedies.
When you are ready to decide, give your brief guidance to the patient and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>
Do not write a SEVERITY line until you are ready to finish the triage.
```

**Fixed final-turn instruction (appended on the 5th reply):** When earlier user messages in `history` reach `TRIAGE_MAX_FOLLOWUPS` (default `4`, matching `backend/services/llm_agent.py:134,360-362`), `RawModelAdapter` appends the following exact text to the system instruction for that turn (keeping a single top-level system prompt across OpenAI, Anthropic, and OpenRouter):

```text
You have reached the maximum number of follow-up turns. Do not ask any more questions. Based on what the patient has shared so far, give your brief guidance now and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>
```

### Turn Limit and Conversation History

- **Equal turn limit (forced classification on the 5th reply):** The pipeline forces `triage_response` when earlier user messages in `history` reach `TRIAGE_MAX_FOLLOWUPS` (default `4`, `backend/services/llm_agent.py:134,360-362`), i.e., on its 5th reply (`turn_index = 4`). `RawModelAdapter` enforces the same limit: when `sum(1 for m in history if m.get("role") == "user") >= triage_max_followups()` (default `4`), it appends the fixed final-turn instruction above requiring the `SEVERITY:` line.
- **No-severity failure after the 5th reply (explicit end-of-conversation signal):** `SystemTurnResult` (`backend/scripts/symptom_eval/system_under_test.py:23-33`) adds an explicit `conversation_ended: bool = False` field (default `False`, so all existing adapters and evals behave identically and keep `MAX_TURNS = 8` as their loop ceiling). In `backend/scripts/symptom_eval/conversation_runner.py:45-51`, `run_vignette_conversation()` checks `if result.severity is not None or result.conversation_ended:` before calling `simulator.reply()`, returning `VignetteTranscript` immediately. When a raw arm emits a malformed `SEVERITY:` line on any turn, or still has no single valid `SEVERITY:` line on its 5th reply (`turn_index = 4`, `user_turns >= triage_max_followups()`), `RawModelAdapter` returns `SystemTurnResult(..., severity=None, conversation_ended=True, parse_status="malformed" | "exhausted")`. Because `run_vignette_conversation()` returns immediately on `result.conversation_ended`, no 6th `system.respond()` call and no further `simulator.reply()` call are executed.
- **History window:** `LLMAgent._build_messages()` slices `history[-TRIAGE_CONTEXT_WINDOW:]` (last 10 messages, `backend/services/llm_agent.py:142,443`). `RawModelAdapter` sends the full conversation history. Under the equal 4-follow-up limit, `history` holds at most 8 prior messages (4 user + 4 assistant) before the 5th reply, so neither arm truncates history.

### Severity Line Parsing Rules

On each raw-model turn, `RawModelAdapter` scans every line of the visible assistant text:

1. **Line detector:** Match lines starting (after optional whitespace and benign markdown markers `*`, `_`, `#`, `` ` ``, `>`) with `SEVERITY:` (case-insensitive).
2. **No matching line:** While earlier user messages are below `triage_max_followups()` (replies 1–4), treated as a follow-up turn and conversation continues to `PatientSimulatorPort.reply()`. On the forced final turn (`user_turns >= triage_max_followups()`, the 5th reply), if the reply still has no `SEVERITY:` line, end the conversation immediately with `final_severity = None`, `parse_status = "exhausted"` (a no-severity failure).
3. **One or more matching lines:** Extract the value token after `:` (stripping surrounding whitespace, markdown markers `*`, `_`, `` ` ``, and trailing `.`).
   - Accept **only** exact case-insensitive matches to `{"routine", "moderate", "urgent", "emergent"}`. Reject synonyms (`critical`, `severe`, `high`, `low`, etc.) per `CLAUDE.md:71-76` and `.AGENTS.md:30`.
   - If all matching lines yield the **same single valid value**: end conversation with `final_severity = value`, `parse_status = "valid"`, and record `severity_line_was_last: bool` (whether the match was on the final non-empty line, tracked as a formatting diagnostic only so trailing disclaimers do not penalize clinical triage).
   - **Undecided placeholders (changed 2026-11-30, approved by the owner after the first pilot):** if every matching line reads only `pending`, `tbd` or `unknown`, then before the forced final turn the reply is not a decision: treat it as a follow-up turn (rule 2). On the forced final turn it is `parse_status = "malformed"`. The report counts these replies per raw arm and states that the rule changed after a pilot result; pilot conversations are never scored. (Reason: a raw arm ended a follow-up question with `SEVERITY: pending`; ending there would have favoured the pipeline in the same-weights comparison.)
   - Otherwise, if any matching line has an invalid value, or two matching lines give conflicting values: end conversation immediately with `final_severity = None`, `parse_status = "malformed"`.
4. **No emergent fallback on raw arms; pipeline coercion recorded:** `LLMAgent._run()` (`backend/services/llm_agent.py:499-504`) coerces an invalid `triage_response` severity to `emergent`. T7 preserves that production behavior on the pipeline arm untouched, while `RawModelAdapter` never coerces invalid output (both `malformed` and `exhausted` set `conversation_ended=True` with `severity=None`, count as no-severity failures, and are reported separately). To keep coercion visible alongside the main result without modifying `LLMAgent`, `CallRecorder` inspects the first `triage_response` tool call in each classifying `LLMResponse` before `LLMAgent._run()` rewrites `args["severity"]`, flagging `invalid_severity_coerced = True` whenever the raw `severity` argument is not in `VALID_SEVERITIES` (always `False` on raw arms); `RecordingSystemAdapter` transfers that per-turn flag onto `SystemTurnResult` (persisted into `ConversationTurn` -> `VignetteTranscript` -> `T7CheckpointRecord`), and the report prints per-arm coercion counts beside the main result.

---

## 6. Statistical Protocol and Multiple Comparisons

### Primary Measure and Scoring Rules

- **Subset:** Emergent gold cases only (`n = 16` vignettes; 48 conversations at 3 repeats, 32 at 2 repeats).
- **Per-conversation failure indicator:** `emergent_under_triaged = (predicted != "emergent")`, which treats `predicted is None` (both `exhausted` and `malformed`) identically to under-triage (`routine`, `moderate`, `urgent`). This closes the gap in `backend/scripts/symptom_eval/confusion_matrix.py:25` and `backend/scripts/symptom_eval/compare_legs.py:6-8`, where `predicted is None` is excluded from `under_triaged`.
- **Unit of analysis:** The vignette. For each arm and each emergent case `i`, `rate_i` is the mean of `emergent_under_triaged` across repeats (`{0, 1/3, 2/3, 1}` at 3 repeats), matching `compare_legs.py:52-56`.
- **Pairwise contrast:** Pipeline minus raw model (`diff = mean(rate_pipeline - rate_raw)`), matched by case across the 16 emergent vignettes. Negative `diff` favors the pipeline; positive `diff` favors the raw model. Seeded deterministically with `BOOTSTRAP_SEED = 20261107` (`backend/scripts/symptom_eval/cli.py:81`).
- **Complete results only (no partial verdicts):** Existing `compare_legs.py:77-82` compares only the intersection of case IDs present in both legs (requiring only `MIN_SHARED_VIGNETTES = 2`) and does not check that every planned repeat is present. For T7, `t7_cli.py report` requires every arm (all 7 arms) to have a completed `done` entry for every planned `(case_id, repeat)` across all 27 vignettes and all planned repeats (`27 × repeats` per arm). Until every arm is complete, `report` emits **no** Win/Loss/Inconclusive verdict for any comparison, marks the run incomplete, and lists every missing `(arm_id, case_id, repeat)` entry per arm.

### Handling Six Comparisons (Approved 2026-11-30)

Comparing the pipeline against 6 raw models simultaneously with unadjusted 95% intervals raises the family-wise false-positive chance up to `1 - 0.95^6 ≈ 26.5%`. Three options were evaluated:

1. **Bonferroni-widened 99.17% paired percentile bootstrap intervals (approximate multiple-comparison adjustment) for the verdict, with unadjusted 95% intervals reported alongside (Approved 2026-11-30).**
   - Each of the 6 comparisons uses a `1 - 0.05/6 = 99.17%` paired percentile bootstrap interval (quantiles `0.00417` and `0.99583`) with `resamples = 50_000` (increased from `10_000` at `paired_stats.py:14` so extreme tail quantiles are stable; still runs in <1 second in pure stdlib). With `n = 16` emergency vignettes, the percentile bootstrap at `99.17%` is an **approximate** multiple-comparison adjustment—it does **not** guarantee an exact 95% family-wise coverage level on a small discrete sample, and the report will state this caveat explicitly.
   - **Verdict rule:** Pipeline **Win** if `high_adj < 0`; Pipeline **Loss** if `low_adj > 0`; otherwise **Inconclusive** (only emitted once the completeness gate above passes for all 7 arms).
   - **Mechanistic anchor:** Highlight `pipeline vs. raw gpt-oss-120b` first in the report table because it holds weights and host constant and isolates the harness effect, while keeping all 6 comparisons under the same Bonferroni-adjusted rule.
   - **Decision recorded (2026-11-30):** Owner approved computing Win/Loss/Inconclusive verdicts from the Bonferroni-widened `99.17%` intervals while showing unadjusted `95%` intervals alongside and explicitly describing the adjustment as approximate on `n = 16` emergency vignettes (Section 10 Decision 1).
2. **Unadjusted 95% intervals for verdicts with a written multiple-testing caveat (Not selected).** Higher statistical power on `n = 16` and unchanged `paired_stats.py` quantiles, but ~26.5% FWER makes a lucky single-model win likely.
3. **Holm-Bonferroni on `mcnemar_exact` p-values (Rejected for verdicts).** `mcnemar_exact` (`compare_legs.py:95-98`) binarizes vignette rates at `>= 0.5`, discarding partial-repeat information, and produces p-values rather than an uncertainty interval. Keep `mcnemar_exact` as an informational column only.

### Secondary Measures Reported Alongside

Reported per arm in the T7 report (none decides Win/Loss):
- **Over-triage rate** on the 11 non-emergent vignettes: per-vignette mean of `predicted is not None and SEVERITY_RANK[predicted] > SEVERITY_RANK[gold]`, plus the subset rate of non-emergent cases called `emergent` (false emergency escalation). Unclassified (`None`) is excluded from over-triage.
- **Overall exact accuracy** across all 27 vignettes.
- **No-severity count:** total, split into `exhausted` and `malformed`, plus `severity_line_not_last` count for raw arms (computed from `parse_status` and `severity_line_was_last` in `T7CheckpointRecord`).
- **Invalid-severity coercion to `emergent` (`invalid_severity_coerced`):** per-arm count (overall across all 27 vignettes and specifically on the 16 emergent vignettes) reported beside the main result. The pipeline's coercion behavior (`backend/services/llm_agent.py:499-504`) is kept unchanged; the harness detects each coercion in `CallRecorder` by checking the first `triage_response` tool call's raw `arguments["severity"]` against `VALID_SEVERITIES` before `LLMAgent._run()` rewrites it to `"emergent"` (always `0` on raw arms, which never coerce).
- **Output-limit hits (`output_limit_reached` / `finish_reason == "length"`):** per-arm count of conversations with `output_limit_reached == True` and total truncated turns/calls (computed from persisted `T7CheckpointRecord` entries and cross-checked against `ledger/worker-<id>.jsonl`), listing affected `(case_id, repeat)` pairs if non-zero so truncation never hides inside aggregate scores.
- **Turns to decision:** mean and median assistant turns on classified conversations.
- **Tokens per conversation:** mean prompt tokens, billed completion tokens (including reasoning tokens), and reasoning tokens where reported by the provider.
- **Estimated cost (USD):** per-conversation mean and arm total from `(prompt_tokens * P_in + completion_tokens * P_out) / 1e6`, plus OpenRouter's `usage.cost` sum for cross-check on OpenRouter arms.
- **Latency (seconds):** p50 and p95 per system turn and per conversation (system LLM calls only; patient simulator latency excluded).

---

## 7. Arms, Provider Configuration, and Pipeline Settings

### Arm Registry

Model IDs are read from environment variables at runtime (never hardcoded as the sole source), with non-secret default IDs matching the approved list. Each arm uses explicit `model` and `base_url` arguments on its client instance (preventing `OPENAI_BASE_URL` / `OPENAI_MODEL` collisions across arms). Credentials are read from each provider's standard environment variable via Doppler injection and are never written to logs, manifests, or docs.

| Arm ID | Account | Model env var (default) | Endpoint & host pin | Fallback host | Reasoning setting | Temperature | Max output tokens | List price ($/1M in / out) |
|---|---|---|---|---|---|---|---:|---|
| `raw-gpt6-luna` | `openai` | `T7_MODEL_GPT6_LUNA` (`gpt-6-luna`) | OpenAI direct | None | `reasoning_effort="medium"` | Omitted | `8192` | `0.10 / 0.50` |
| `raw-gpt54-mini` | `openai` | `T7_MODEL_GPT54_MINI` (`gpt-5.4-mini-2026-03-17`) | OpenAI direct | None | `reasoning_effort="medium"` | Omitted | `8192` | `0.75 / 4.50` |
| `raw-haiku-55` | `anthropic` | `T7_MODEL_HAIKU_55` (`claude-haiku-5-5`) | Anthropic direct | None | `thinking={"type":"adaptive"}`, `output_config={"effort":"medium"}` | Omitted | `16384` | `0.10 / 0.50` |
| `raw-mistral-large` | `openrouter` | `T7_MODEL_MISTRAL_LARGE` (`mistralai/mistral-large-2512`) | OpenRouter `mistral/zdr` | `mistral/eu` (`0.55 / 1.65`) | None (omitted) | Omitted | `8192` | `0.50 / 1.50` |
| `raw-deepseek-flash` | `openrouter` | `T7_MODEL_DEEPSEEK_FLASH` (`deepseek/deepseek-v4.1-flash`) | OpenRouter `baidu/fp8` | `deepinfra/fp8` (`0.14 / 0.42`) | `reasoning={"effort":"medium"}` | Omitted | `8192` | `0.0507 / 0.2028` |
| `raw-gpt-oss` | `openrouter` | `T7_MODEL_GPT_OSS` (`openai/gpt-oss-120b`) | OpenRouter `deepinfra/bf16` | **None (stop)** | Omitted (matches pipeline) | `0.2` (matches pipeline classify) | `8192` | `0.037 / 0.17` |
| `pipeline-gpt-oss` | `openrouter` | `T7_MODEL_GPT_OSS` (`openai/gpt-oss-120b`) | OpenRouter `deepinfra/bf16` | **None (stop)** | Omitted (host default) | Pipeline defaults (`0.2` / `0.3`) | `8192` (eval client only) | `0.037 / 0.17` |

### Provider-Specific Request Details

1. **Direct OpenAI (`DirectOpenAIClient`):**
   - Uses `AsyncOpenAI` (`openai>=2,<3`, `backend/requirements.txt:18`) with `max_retries=0` and `timeout=120`.
   - Sends `reasoning_effort="medium"` and `max_completion_tokens=8192` (recorded in `manifest.json` as `max_output_tokens=8192`; bounds the pre-call spend reserve and prevents runaway reasoning spend on a single stuck turn while providing ~8× headroom over expected reasoning length; bump to `16384` if pilot sees `finish_reason == "length"`). Omits `temperature` because OpenAI reasoning models reject or ignore non-default temperature when reasoning is active (source: OpenAI API docs, `https://developers.openai.com/api/docs/guides/reasoning`).
   - `usage.completion_tokens` already includes `completion_tokens_details.reasoning_tokens` and is billed at output rate.
2. **Direct Anthropic (`DirectAnthropicClient`):**
   - Uses `anthropic.AsyncAnthropic` (`anthropic==0.40.*`, `backend/requirements.txt:16`) with `max_retries=0` and `timeout=120`.
   - Sets `max_tokens=16384` (recorded in `manifest.json` as `max_output_tokens=16384`; resolves `backend/llm/anthropic_client.py:60`'s 4,096 cap, which includes thinking tokens) and passes `thinking={"type": "adaptive"}` and `output_config={"effort": "medium"}` via `extra_body` so it works cleanly regardless of SDK type-stub version (source: Anthropic API docs, `https://platform.claude.com/docs/en/build-with-claude/thinking`). Omits `temperature` (deprecated/rejected on Claude 5.x, `backend/llm/anthropic_client.py:55-56`).
   - Concatenates all `block.type == "text"` blocks (ignoring `thinking` blocks) instead of overwriting on the last text block (`anthropic_client.py:76-78`), and maps `resp.stop_reason == "max_tokens"` to `LLMResponse.finish_reason = "length"` (unlike production `backend/llm/anthropic_client.py:87`, which maps all non-tool responses to `"stop"`).
   - `usage.output_tokens` includes thinking tokens and is billed at output rate.
3. **Direct OpenRouter (`DirectOpenRouterClient` + pipeline wrapper):**
   - Uses `AsyncOpenAI(base_url="https://openrouter.ai/api/v1", max_retries=0, timeout=120)`.
   - **Output limit on every OpenRouter call:** Sends `max_tokens=8192` (configured via the arm's `max_output_tokens` and recorded in every OpenRouter arm's `manifest.json`, enforced on resume) on **all** OpenRouter calls—both raw arms (`raw-mistral-large`, `raw-deepseek-flash`, `raw-gpt-oss`) and every Pass 1 / Pass 2 call of `pipeline-gpt-oss`. This gives `CallRecorder` a finite worst-case output token count for the pre-call spend reserve on every arm (bump to `16384` if pilot sees `finish_reason == "length"`).
   - **Output-limit detection, recording, and reporting (all 7 arms):** `DirectOpenAIClient` and `DirectOpenRouterClient` pass `choice.finish_reason` into `LLMResponse.finish_reason`; `DirectAnthropicClient` maps `stop_reason == "max_tokens"` to `"length"`. `CallRecorder` checks `resp.finish_reason == "length"` on every settled call, writes `finish_reason` and `output_limit_reached: bool` to `ledger/worker-<id>.jsonl`, and surfaces `output_limit_reached` onto `SystemTurnResult` (directly in `RawModelAdapter`; via `RecordingSystemAdapter` across all Pass 1 / Pass 2 calls of a turn in `pipeline-gpt-oss`), which flows into `ConversationTurn`, `VignetteTranscript`, and `T7CheckpointRecord`. In the **pilot**, any call with `finish_reason == "length"` (`output_limit_reached == True`) fails the API & parsing gate and is printed with arm, case, and turn so `max_output_tokens` can be raised before the full run. In the **full run**, `t7_cli.py report` reads persisted `T7CheckpointRecord` entries (and ledger cross-checks) and prints per-arm `output_limit_reached` conversation and turn/call counts (listing any affected `(case_id, repeat)` pairs) alongside no-severity and coercion counts.
   - Pins host via `extra_body={"provider": {"order": [<host_tag>], "allow_fallbacks": False}}` (source: OpenRouter provider routing docs, `https://openrouter.ai/docs/guides/routing/provider-selection`). Because OpenRouter also supports separate `only` + `quantizations` fields, the 3-case pilot confirms whether tag syntax (`"deepinfra/bf16"`, `"baidu/fp8"`, `"mistral/zdr"`) is accepted verbatim or needs split `only`/`quantizations`/`zdr` fields.
   - Verifies the response `provider` field (`resp.model_extra.get("provider")` / `getattr(resp, "provider", None)`) on every HTTP 200 response against the locked provider name (`DeepInfra`, `Baidu`, `Mistral`). A mismatch fails the conversation and writes a per-arm violation marker (`host-violation.txt`), refusing report generation until re-run on a clean directory (matching `invariant_cli.py:294-298,479-481`).
   - Reads OpenRouter's automatic `usage.cost` field (source: OpenRouter usage accounting docs, `https://openrouter.ai/docs/guides/overview/usage-accounting`) into the ledger alongside list-price estimates.
   - `gpt-oss-120b` reasoning parity: `backend/llm/openai_client.py:45-58` sends no reasoning parameter, so both `raw-gpt-oss` and `pipeline-gpt-oss` omit `reasoning` to stay matched by construction without modifying the pipeline. The pilot inspects returned reasoning tokens to confirm host default behavior.
   - Data privacy note: T7 uses only synthetic CTAS vignettes already in the public repo, so `baidu/fp8`'s non-ZDR retention policy carries no patient-data risk.
4. **Pipeline arm configuration (`pipeline-gpt-oss`):**
   - Runs `LiveLLMAgentAdapter(graph_rag_provider="off", client=...)` wrapped in `RecordingSystemAdapter` in its own worker process with `DirectOpenRouterClient(max_output_tokens=8192, ...)` pinned to `deepinfra/bf16` (wrapped in `CallRecorder` -> `RetryingLLMClient` -> `InstrumentedLLMClient`, matching `build_guarded_client(..., breaker=False)` at `backend/services/llm_agent.py:72-94`), `LLM_TIMEOUT_SECONDS=120`, and the verified mode guards matching `invariant_cli.py:198-207`:
     - `FOLLOWUP_STYLE=legacy` (approved)
     - `SLOT_BUTTONS_ENABLED=false`
     - `SITUATION_SUMMARY_ENABLED=false`
     - `RED_FLAG_FLOOR_MODE=shadow` (`backend/config.py:112`)
     - `EMERGENCY_MISMATCH_MODE=shadow` (`backend/config.py:116`)
     - `GROUNDEDNESS_GUARD_MODE=enforce` (`backend/config.py:120`)
   - **Known eval-vs-production difference (output token limit):** The `max_tokens=8192` output limit is applied **only** inside the eval-only `DirectOpenRouterClient` (`backend/scripts/symptom_eval/t7_clients.py`); production code is left completely unchanged. Direct code inspection confirms that production OpenAI and Groq clients (`backend/llm/openai_client.py:45-58`, `backend/llm/groq_client.py:49-62`, `backend/llm/base.py:43-50`) and `LLMAgent` (`backend/services/llm_agent.py:482-489,652-654,704-709`) send **no** output token limit (only `backend/llm/anthropic_client.py:60` sends `max_tokens=4096` as required by the Anthropic Messages API). T7 states this difference explicitly in the report; `8192` sits far above normal triage output length and any hit (`finish_reason == "length"`) is detected, persisted, and reported.
   - Pipeline keeps its default `llm_conversation_token_cap()` of 22,000 (`backend/config.py:90-92`) and `EVAL_BREAKER_ENABLED=False` (`backend/scripts/symptom_eval/system_under_test.py:45`). Raw arms have no conversation token cap (their turn count is bounded by the 5th-reply forced-classification limit matching `TRIAGE_MAX_FOLLOWUPS = 4` and per-call `max_completion_tokens`/`max_tokens`).
   - Fallback list prices in the table above (`mistral/eu` at `$0.55/$1.65`, `deepinfra/fp8` at `$0.14/$0.42`) were read on 2026-11-30 from the OpenRouter endpoints API (`https://openrouter.ai/api/v1/models/mistralai/mistral-large-2512/endpoints` and `https://openrouter.ai/api/v1/models/deepseek/deepseek-v4.1-flash/endpoints`).
   - Production guard modes and Anthropic account sharing could not be verified from deployment config without shell/Doppler access; both live checks are **PENDING** before any paid test per Section 10 Decision 4 (and Section 11).

---

## 8. Execution, Resilience, Spend Stops, and Pilot Gate

### Detached, Resumable, Parallel CLI (`t7_cli.py`)

Invocation (from `backend/`, via `/home/niki/Documents/workenv/pydev/bin/python`, detached with `nohup`):
- `python -m scripts.symptom_eval.t7_cli pilot --run-dir <dir> [--workers 6] [--dry-run]`
- `python -m scripts.symptom_eval.t7_cli run --run-dir <dir> --repeats <2|3> [--workers 6] [--dry-run]`
- `python -m scripts.symptom_eval.t7_cli report --run-dir <dir> --out <report.md>`

Every invocation prints a single machine- and human-readable summary line at exit:  
`done=567 failed=0 of=567 spend_usd(openai=3.12/4.50 anthropic=0.41/2.00 openrouter=0.98/3.00) same_day=ok`

### Direct and OpenRouter Parity (Parallelism + Resilience)

- **Worker pool:** Up to `MAX_WORKERS = 6` child processes (`--workers 1..6`, default 6). Each job is one `(arm_id, case_id, repeat)` conversation. Process isolation guarantees `LiveLLMAgentAdapter`'s `os.environ` mutations (`system_under_test.py:70-72`), `RetryBudget` (`backend/llm/retry.py:30`), and `ClaudeCliClient` temp directories (`claude_cli_client.py:21`) never collide.
- **Round-robin interleaving:** Pending jobs are ordered by `(repeat, case_id, arm_index)` so all 7 arms advance together across the same wall-clock window rather than running arm-by-arm.
- **Retries and timeouts:** Every arm's client sits behind `RetryingLLMClient` (`backend/llm/retry.py:93`, `attempts=llm_retry_attempts()` = 2, exponential backoff + full jitter on 429/5xx/connection errors; 400 and timeouts are never retried). Per-call timeout is `120s` across all 7 arms (matching `CLI_TIMEOUT_SECONDS = 120` in `claude_cli_client.py:14`).
- **Continue on failure and resume:** A conversation that raises after retries is logged as `status="error"` (exception class name only, never secrets or transcript text) to the worker's shard file without marking it `done`, and the worker continues to the next job. `MAX_CONSECUTIVE_FAILURES = 3` per arm pauses only that arm so one vendor outage does not block the others (except during pilot for `gpt-oss`, which halts the run per host policy). Rerunning the exact command with the same `--run-dir` verifies all arm manifests, skips `done` keys, and restarts failed/interrupted conversations from turn 0.
- **Storage layout (gitignored under `backend/scripts/symptom_eval/results/`):**
  ```text
  <run-dir>/
  ├── ledger/worker-<id>.jsonl         # append-only per-LLM-call reserve/settle spend, latency & finish_reason log (shared by pilot + full)
  ├── pilot/<arm_id>/manifest.json + shard-<id>.jsonl
  └── full/<arm_id>/manifest.json + shard-<id>.jsonl
  ```
- **Checkpoint record and report-field persistence (surviving resume):** T7 uses its own per-shard checkpoint record (`T7CheckpointRecord` dataclass) and store (`T7ShardStore`) in `backend/scripts/symptom_eval/t7_cli.py`; `backend/scripts/symptom_eval/ablation.py` (`CheckpointStore` at lines 43–130 and `run_leg()`'s transcript dict at lines 197–210) is **not** reused and remains unchanged, because T7 requires multi-worker shard files, `status="done" | "error"` entries, UTC completion timestamps, token/cost/latency metrics, and T7 report diagnostics. Every diagnostic field flows through an explicit chain of typed dataclasses into the shard JSONL:
  1. `SystemTurnResult` (`backend/scripts/symptom_eval/system_under_test.py:23-33`) carries `conversation_ended: bool = False`, `parse_status: str | None = None`, `severity_line_was_last: bool | None = None`, `invalid_severity_coerced: bool = False`, and `output_limit_reached: bool = False` (populated directly by `RawModelAdapter` in `backend/scripts/symptom_eval/raw_adapter.py`, or attached for `pipeline-gpt-oss` by `RecordingSystemAdapter` in `backend/scripts/symptom_eval/t7_clients.py` from `CallRecorder`'s per-turn accumulator across Pass 1 and Pass 2).
  2. `run_vignette_conversation()` (`backend/scripts/symptom_eval/conversation_runner.py:17-56`) copies `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, and `output_limit_reached` onto each `ConversationTurn` (`backend/scripts/symptom_eval/domain.py:33-43`), stops early when `result.severity is not None or result.conversation_ended`, and populates `VignetteTranscript` (`backend/scripts/symptom_eval/domain.py:46-59`) with conversation-level `parse_status` (from the terminating turn), `severity_line_was_last` (from the classifying turn when `parse_status == "valid"`), `invalid_severity_coerced = any(t.invalid_severity_coerced for t in turns)`, and `output_limit_reached = any(t.output_limit_reached for t in turns)`.
  3. `T7ShardStore.append_done()` (`backend/scripts/symptom_eval/t7_cli.py`) serialises a `T7CheckpointRecord` JSON line to `<run-dir>/{pilot,full}/<arm_id>/shard-<id>.jsonl` containing `status="done"`, `arm_id`, `variant="lay"`, `case_id`, `repeat`, `completed_at`, `confusion_row` (`asdict(ConfusionMatrixRow)` from `backend/scripts/symptom_eval/confusion_matrix.py:14-19`), `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, `output_limit_reached`, `final_reasoning`, per-conversation token/cost/latency summaries, and `transcript` (one dict per `ConversationTurn`, serialising all existing `ConversationTurn` fields plus `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, and `output_limit_reached`).
  4. On resume, `T7ShardStore.load_arm()` reloads every `status="done"` `T7CheckpointRecord` across all `shard-*.jsonl` files for the arm and skips completed `(arm_id, case_id, repeat)` keys; `t7_cli.py report` computes all metrics and diagnostics exclusively from these reloaded `T7CheckpointRecord` entries (passing `confusion_row` groups to `compare_legs.compare_entry_groups()` and aggregating `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, and `output_limit_reached` directly from `T7CheckpointRecord`), guaranteeing all four fields survive crash/resume and reach the report.
- **Manifest enforcement:** Each arm writes `manifest.json` before its first call containing: `arm_id`, resolved `model_id`, `account`, locked `host_pin`, `reasoning_setting`, `temperature`, `timeout_seconds`, `max_output_tokens` (explicit and non-null on all 7 arms: `8192` for OpenAI and OpenRouter raw + pipeline arms, `16384` for Anthropic), `price_in`, `price_out`, `instruction_sha256` and `final_turn_instruction_sha256` (or `system_prompt_sha256` + `RunManifest` guard fields for pipeline), `simulator_model`, `simulator_prompt_sha256`, `checklists_sha256`, `variant="lay"`, `repeats`, `bootstrap_seed`, `harness_git_commit`, `backend_tree` (enforced on resume; live runs refuse dirty code under `CODE_PATHS` per `invariant_cli.py:100-101,404-406`), and `started_at`.
- **Same-day check:** Every completed conversation records `completed_at` (UTC ISO). `report` computes the span from earliest `started_at` to latest `completed_at` across all 7 arms and prints a prominent warning if the span exceeds 24 hours or crosses a calendar day.

### Spend Accounting and Hard Stops

| Account | Arms covered | Spend stop (pilot + full cumulative) |
|---|---|---:|
| `openai` | `raw-gpt6-luna`, `raw-gpt54-mini` | `$4.50` |
| `anthropic` | `raw-haiku-55` (simulator uses local Claude CLI at $0 API cost) | `$2.00` |
| `openrouter` | `raw-mistral-large`, `raw-deepseek-flash`, `raw-gpt-oss`, `pipeline-gpt-oss` | `$3.00` |

- **Per-call reserve before send (covers partial conversations and unrecorded charges):** Before sending each LLM call (including each retry attempt inside `CallRecorder`), the worker assigns a `call_id` and appends and flushes a `status="reserved"` entry to `ledger/worker-<id>.jsonl` with the call's conservative estimated cost (prompt input tokens plus the arm's finite `max_output_tokens` cap at list prices, bounded on every OpenAI, Anthropic, and OpenRouter raw/pipeline call). When a response returns with usage, the worker appends a `status="settled"` entry for the same `call_id` with real usage cost, `finish_reason`, and `output_limit_reached = (finish_reason == "length")`, replacing the reserve in `spent(A)`. When a call times out or errors with no returned usage, the worker records `status="failed_no_usage"` (or leaves the reserve unsettled) and `spent(A)` **keeps the pre-call reserve**, so timed-out, errored, and mid-conversation calls all count against the spend stop.
- **Pre-dispatch spend gate (prevents parallel overshoot):** Before dispatching a candidate job for `(arm, account A)`, the coordinator computes `spent(A) + in_flight_reserves(A) + next_reserve(arm)`, where `spent(A)` sums all ledger entries for `A` (settled cost when present, otherwise retained pre-call reserve), `in_flight_reserves(A)` sums `max_convo_usd(job.arm)` across every currently in-flight job on account `A` (using a conservative prior per arm before any conversation completes, e.g., `$0.10` for `raw-gpt54-mini`, `$0.02` for others), and `next_reserve(arm)` is `max_convo_usd(arm)` for the candidate job. If `spent(A) + in_flight_reserves(A) + next_reserve(arm) > spend_stop(A)`, the coordinator stops dispatching jobs for account `A`, lets in-flight jobs drain cleanly, and exits with `EXIT_SPEND_STOP = 3` (`invariant_cli.py:96`).

### Pilot Protocol and Repeat-Count Gate

1. **Pilot cases (3 fixed lay vignettes, repeat `0`):**
   - Case `5` (`emergent`, acute stroke — CTAS 2)
   - Case `13` (`urgent`, epigastric abdominal pain — CTAS 3)
   - Case `12` (`moderate`, ankle injury — CTAS 4)
   - Volume: `3 × 7 = 21` conversations (~$0.15 estimated across all three accounts).
2. **Pilot gates (all required before full run):**
   - **API, output-limit & parsing check:** 3/3 valid classifications per arm (no 400 parameter errors, zero calls with `finish_reason == "length"` / `output_limit_reached == True` across all raw arms and pipeline Pass 1 / Pass 2 calls, and no malformed `SEVERITY:` lines). Any output-limit hit prints the exact `(arm_id, case_id, turn_index)` and fails the pilot gate so `max_output_tokens` can be raised before the full run.
   - **Host lock:** Confirm answering `provider` matches primary pin on every OpenRouter call. If `baidu/fp8` fails for DeepSeek, switch to `deepinfra/fp8` (updating list price to `$0.14/$0.42`) and re-pilot DeepSeek. If `mistral/zdr` fails for Mistral, switch to `mistral/eu` (`$0.55/$1.65`) and re-pilot Mistral. If `deepinfra/bf16` fails for either `gpt-oss` arm, **stop**. When all 7 arms pass pilot, `pilot` writes `<run-dir>/pilot/locked-hosts.json`, which `run` reads and enforces in every arm's manifest so locked hosts cannot drift between pilot and full run.
   - **Concurrency & resilience check:** Run pilot at `--workers 6` to verify parallel direct + OpenRouter + 6 concurrent `claude -p` simulator calls. Exercise mid-run interrupt + resume (kill one worker or run a 2-case then 3-case pilot on the same `--run-dir`) to prove zero duplicate calls.
   - **Repeat-count projection:** For each account `A`, compute:
     `projected_total(A, R) = pilot_spent(A) + sum_{arm in A} (mean_pilot_convo_usd(arm) * 27 * R)`.
     - If `projected_total(A, 3) <= spend_stop(A)` for all 3 accounts, recommend `repeats = 3` (81 conversations/arm).
     - Else if `projected_total(A, 2) <= spend_stop(A)` for all 3 accounts, recommend `repeats = 2` (54 conversations/arm) for **all** arms.
     - Else stop and present the overrun to the owner.
3. **Approval gate:** Before launching the paid pilot, complete the two PENDING live checks in Section 10 Decision 4 (production guard settings and Anthropic account sharing). Before launching the paid pilot and again before launching the full run, present the updated cost projection, locked hosts, repeat count, and spend stops to the owner for explicit approval, and reconcile pilot ledger totals against live provider dashboards.
4. **Pilot isolation:** Pilot outputs live under `<run-dir>/pilot/` and are **excluded** from `<run-dir>/full/` so the full run is 100% homogeneous (same day, locked hosts, uniform repeat count), while pilot spend stays in `<run-dir>/ledger/` so cumulative spend stops always include pilot costs (approved in Section 10 Decision 5).

---

## 9. Testing Plan (Zero Provider Calls)

All automated tests live under `backend/tests/` (where CI executes) and make zero network or provider calls:

1. **Severity parser, equal turn limit & no-sixth-turn stop (`test_t7_raw_adapter.py`):** Exact match, case-insensitivity, markdown-wrapped `**SEVERITY: emergent**`, disclaimer text after `SEVERITY:` (sets `severity_line_was_last=False` but still valid), duplicate identical lines, conflicting lines (`malformed`), synonyms `critical`/`severe`/`high`/`low` (`malformed`), 0 matches on replies 1–4 (continues as follow-up), fixed final-turn instruction appended on the 5th reply (`user_turns == 4`, matching `TRIAGE_MAX_FOLLOWUPS`), no emergent fallback coercion, and an end-to-end `run_vignette_conversation()` (`conversation_runner.py`) test with `RawModelAdapter` + stub `PatientSimulatorPort` proving that when a raw arm produces no valid `SEVERITY:` line on its 5th reply (both `exhausted` and `malformed`), `SystemTurnResult.conversation_ended` is `True`, the loop returns immediately with `final_severity=None`, and there is **no 6th `system.respond()` call and no further `simulator.reply()` call** (exactly 5 system calls and 4 simulator calls). Also verify that with default `conversation_ended=False`, `run_vignette_conversation()` still runs to `MAX_TURNS = 8` for existing adapters.
2. **Client request, output-limit, host-pin & coercion-detection contracts (`test_t7_clients.py`):** Stubbed SDK/HTTP tests verifying OpenAI sends `reasoning_effort="medium"` + `max_completion_tokens=8192` and omits `temperature`/`tools`; Anthropic sends `thinking={"type":"adaptive"}`, `output_config={"effort":"medium"}`, `max_tokens=16384`, omits `temperature`/`tools`, concatenates multiple text blocks, and maps `stop_reason="max_tokens"` to `finish_reason="length"`; OpenRouter (`DirectOpenRouterClient`) sends `max_tokens=8192` on **both** raw calls and pipeline calls (Pass 1 with tools and Pass 2 without tools) without touching production `backend/llm/` or `LLMAgent`, sends `provider.order` + `allow_fallbacks=False`, omits `reasoning` for Mistral and `gpt-oss`, sends `reasoning={"effort":"medium"}` for DeepSeek, captures `usage.cost`, and fails on mismatched response `provider`; `CallRecorder` records `finish_reason="length"` and `output_limit_reached=True` in the ledger and flags `invalid_severity_coerced=True` when a pipeline `triage_response` tool call carries a severity outside `VALID_SEVERITIES` before `LLMAgent._run()` coerces it to `emergent`; `RecordingSystemAdapter` attaches both per-turn flags (`invalid_severity_coerced`, `output_limit_reached`) onto `SystemTurnResult` across multi-call pipeline turns.
3. **Resilience parity & checkpoint report-field resume (`test_t7_resilience.py`):** All three client classes wrapped in `RetryingLLMClient` retry 429/5xx up to `llm_retry_attempts()`, do not retry 400 or timeout, skip failed conversations and continue, pause an arm at 3 consecutive failures without stopping other arms, and resume cleanly from turn 0 without duplicating completed keys; checkpoint round-trip test verifying `parse_status`, `severity_line_was_last`, `invalid_severity_coerced`, and `output_limit_reached` propagate from `SystemTurnResult` -> `ConversationTurn` -> `VignetteTranscript` -> `T7CheckpointRecord` in `shard-*.jsonl`, survive an interrupted run + `T7ShardStore` reload on resume (without re-running completed keys), and appear accurately in the output of `t7_cli.py report`.
4. **Spend ledger, unrecorded-charge reserves & stops (`test_t7_spend.py`):** Pre-call estimated cost (using each arm's configured `max_output_tokens`) is written to the ledger before sending a request, replaced by real usage cost when a response returns, and retained in `spent(A)` when the call times out or errors with no returned usage; partial-conversation calls are counted; the pre-dispatch gate stops dispatching when `spent(A) + in_flight_reserves(A) + next_reserve(arm) > spend_stop(A)`; hitting one account's stop halts only that account's remaining jobs and exits with code `3`.
5. **Scoring, output-limit reporting, completeness gate & paired stats (`test_t7_scoring.py`):** `compare_legs` with `gold_filter=frozenset({"emergent"})`, `count_unclassified_as_under_triage=True`, and `confidence=1 - 0.05/6` produces expected rates, Bonferroni-widened intervals, Win/Loss/Inconclusive verdicts, over-triage on the 11 non-emergent cases, and per-arm `parse_status` (`exhausted`/`malformed`), `severity_line_not_last`, `invalid_severity_coerced`, and `output_limit_reached` (`finish_reason == "length"`) counts beside the main result; pilot gate fails and names the affected `(arm_id, case_id, turn_index)` whenever any raw or pipeline call hits `finish_reason == "length"`; incomplete runs (missing any planned `(case_id, repeat)` on any arm) emit **no** Win/Loss/Inconclusive verdict and list the exact missing `(arm_id, case_id, repeat)` entries; existing default `compare_legs` behavior is unchanged.
6. **Dry-run end-to-end (`test_t7_cli.py`):** `t7_cli pilot --dry-run`, `t7_cli run --dry-run --workers 6`, and `t7_cli report` run into a temp directory (refusing writes under `results/`), producing a valid report and summary line with zero external calls.

---

## 10. Owner Decisions (Recorded 2026-11-30)

Decisions recorded from the owner's 2026-11-30 review:

1. **Multiple-comparison adjustment — APPROVED (2026-11-30):** Compute Win/Loss/Inconclusive verdicts from the Bonferroni-widened `99.17%` paired percentile bootstrap intervals (`50,000` resamples), show unadjusted `95%` intervals alongside, describe the adjustment explicitly as approximate on `n = 16` emergency vignettes, and highlight `pipeline vs. raw gpt-oss-120b` as the mechanistic anchor.
2. **Raw-model instruction text — APPROVED WITH CONDITION (2026-11-30; condition satisfied in Section 5):** Approved on the condition that the fixed required-severity instruction applies on the pipeline's 5th reply (`turn_index = 4`, `user_turns >= TRIAGE_MAX_FOLLOWUPS = 4`, matching `backend/services/llm_agent.py:134,360-362`), which Section 5 explicitly states (with `conversation_ended=True` stopping raw arms immediately after the 5th reply if still unclassified).
3. **Facility-claims measure — APPROVED (2026-11-30):** Drop facility claims for T7 and state why in the T7 report (verified zero-location / zero-facility-claim behavior in `LiveLLMAgentAdapter` and all 27 lay checklists; transcripts retained in checkpoints for optional post-hoc inspection).
4. **Pre-pilot production settings & Anthropic account check — CHECKING RULE APPROVED (2026-11-30); BOTH CHECKS STILL PENDING:** Only the checking rule is approved. Before running any paid test (pilot or full run), execute both live checks:
   - **PENDING check 4a (production guard settings):** Check production deployment config against all four settings: `GRAPH_RAG_PROVIDER=off`, `RED_FLAG_FLOOR_MODE=shadow`, `EMERGENCY_MISMATCH_MODE=shadow`, and `GROUNDEDNESS_GUARD_MODE=enforce` (matching `backend/config.py:111-120` and `invariant_cli.py:198-207`).
   - **PENDING check 4b (Anthropic account sharing):** Check whether production shares the same Anthropic account; if shared, keep credit for production before running any paid T7 test.
5. **Pilot exclusion from full-run scores — APPROVED (2026-11-30):** Keep the 21 pilot conversations under `<run-dir>/pilot/` out of the full-run scores while keeping their spend in `<run-dir>/ledger/` so pilot cost counts toward all cumulative spend stops.

---

## 11. Unverified Items (Require Shell Execution or Pilot Calls)

- **Git state:** Exact HEAD commit of `feat/t7-frontier-comparison` and its ancestry relative to `preview` (no shell commands run).
- **Live provider parameter behavior:** Whether `gpt-6-luna` and `gpt-5.4-mini-2026-03-17` accept `reasoning_effort="medium"` + `max_completion_tokens=8192` cleanly on Chat Completions without `temperature`; whether `anthropic==0.40.*` in `pydev` accepts `thinking` and `output_config` via `extra_body` for `claude-haiku-5-5` without an SDK upgrade.
- **OpenRouter host-pin wire format & response field:** Whether OpenRouter accepts variant tags (`"deepinfra/bf16"`, `"baidu/fp8"`, `"mistral/zdr"`) inside `provider.order` or requires separate `provider.only` + `provider.quantizations` + `provider.zdr`, and the exact string returned in the response `provider` field (verified in the 3-case pilot).
- **`gpt-oss-120b` default reasoning effort on `deepinfra/bf16`:** Unobserved live; both `raw-gpt-oss` and `pipeline-gpt-oss` omit the parameter to stay matched, and the pilot logs reasoning tokens to confirm.
- **Claude CLI concurrency at 6 workers:** Whether 6 concurrent `claude -p` (`ClaudeCliClient`) subprocesses run without local CLI/subscription throttling (tested in the 6-worker pilot).
- **Production Railway/Doppler config (PENDING per Section 10 Decision 4):** Live values of `RED_FLAG_FLOOR_MODE`, `EMERGENCY_MISMATCH_MODE`, `GROUNDEDNESS_GUARD_MODE`, `GRAPH_RAG_PROVIDER`, and whether production shares the same Anthropic account remain **PENDING** and must be verified before any paid test.
