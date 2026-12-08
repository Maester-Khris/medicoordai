# Agentic Sufficiency (A5) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the fixed minimum-turn gate with a code-owned stop rule, behind a flag that defaults to `off`, and add the offline checks that the one-off pass/fail test (A6) will use.

**Architecture:** A pure module `backend/services/triage_state.py` holds the required set, quote verification and the stop decision (no LLM or HTTP imports). `llm_agent.py` calls it: the model reports cumulative facts through a new `report_facts` tool, code verifies them, and code picks the next question. The eval side gets a gate-1 checker, a deterministic elicitation arm and a runner.

**Tech Stack:** Python 3.11 (pydev env), FastAPI, pytest, existing `symptom_eval` package, `shared/types.ts`.

**Spec:** `docs/superpowers/specs/2026-12-02-agentic-sufficiency-design.md`. Read it first; this plan decides only what the spec leaves open.

## Global Constraints
- Python: always `source /home/niki/Documents/workenv/pydev/bin/activate` first. Never the system interpreter, never a new venv, never `pip --user`. New dependencies: none expected; if one is needed stop and report.
- Env vars are injected with `doppler run --` unless already exported. Never a raw `.env` file, never a secret value in code, docs, commit messages or logs.
- Severity values are exactly `routine | moderate | urgent | emergent`. Never `critical`, `severe`, `high`, `low`.
- Type hints on every function signature; Pydantic or frozen dataclasses for structured data. New response fields go in `shared/types.ts` first.
- Flag `TRIAGE_SUFFICIENCY` takes `off | shadow | enforce`, default `off`, read with `guard_mode("TRIAGE_SUFFICIENCY", "off")` from `backend/config.py`. With `off`, behaviour and the system prompt are byte-identical to today.
- Commit style: one-line conventional commit, no body, no AI or co-author lines. One commit per task, all of the task's files in one `git add <f1> <f2> ...`. Never commit to `main` or `preview`. Work on a throwaway branch cut from `feat/agentic-sufficiency-and-map-navigation`.
- Paid model runs (Task 8 run step) need the owner's approval first. Everything else here runs offline.
- Run commands from `backend/`. The test command is `doppler run -- pytest <path> -q`.

## Review Focus
1. **Malformed model report** (not a list, missing keys, duplicate or unknown item ids): ignored without an exception, items stay missing. Test in Task 1.
2. **Quote taken from the assistant's text or not present in patient text:** rejected. Test in Task 1.
3. **Hallucinated or empty complaint code:** universal screen only. Test in Task 1.
4. **Provider returns no `report_facts` at all:** the agent keeps asking up to the cap and the final severity is never `routine`. Test in Task 5.
5. **Cap or token cap with gaps and a model severity of `emergent` or `urgent`:** severity is not lowered. Test in Task 1 (`apply_cap_floor`) and Task 5.

## File Structure
- Create `backend/services/triage_state.py` (pure core).
- Create `backend/tests/services/test_triage_state.py`.
- Modify `backend/config.py` (+ `backend/tests/test_config.py`): mode getter.
- Modify `backend/llm/tools.py`, `backend/llm/prompts.py`: `REPORT_FACTS` tool and the prompt block.
- Modify `backend/services/llm_agent.py`: shadow then enforce wiring; `backend/tests/services/test_llm_agent_sufficiency.py` (create).
- Modify `shared/types.ts`, `docs/API.md`.
- Create `backend/scripts/symptom_eval/sufficiency_checks.py`, `elicitation_code_arm.py`, `sufficiency_run.py` and tests under `backend/tests/scripts/`.
- Modify `CHANGELOG.md` (Sprint 26 entry line) in Task 8 only.

## Review checkpoints (at most three)
After Task 2 (core, Claude reviews), after Task 5 (integration, Claude reviews), after Task 8 (eval, Claude reviews). Executors: Tasks 1 and 5 contain safety logic, so they are written or fixed by Claude (Tier 1); Tasks 2 to 4 and 6 to 8 by Neon High, reviewed by Claude.

---

### Task 1: Pure core `triage_state.py` (Tier 1, Claude)

**Files:** Create `backend/services/triage_state.py`; test `backend/tests/services/test_triage_state.py`.

**Interfaces:**
- Consumes: `services.red_flags.RED_FLAG_PATTERNS` (category names), `find_red_flags(texts)`, `_normalise` semantics (re-implement the same normalisation locally or import the function; do not duplicate the regex lists), the data file `backend/triage/resources/symptom_triage_data.json` loaded as `list[dict]`.
- Produces (exact names, used by Tasks 3 to 8):
  - `@dataclass(frozen=True) RequiredItem(item_id: str, question: str, source: Literal["universal","complaint"], ctas_level: int | None)`
  - `@dataclass(frozen=True) VerifiedFact(item_id: str, status: Literal["answered","declined"], quote: str | None, basis: Literal["quote","regex"])`
  - `KnownFacts = dict[str, VerifiedFact]`
  - `@dataclass(frozen=True) Decision(action: Literal["classify","ask","classify_with_gaps"], next_item: RequiredItem | None, missing: tuple[RequiredItem, ...])`
  - `UNIVERSAL_QUESTIONS: dict[str, str]` (one fixed question per category in `RED_FLAG_PATTERNS`; plain wording; exactly one question mark each)
  - `required_items(complaint_code: str | None, data: list[dict] | None = None) -> tuple[RequiredItem, ...]`
  - `verify_facts(reported: object, patient_texts: Sequence[str], regex_categories: Sequence[str] = ()) -> KnownFacts`
  - `missing_items(required: Sequence[RequiredItem], known: KnownFacts) -> tuple[RequiredItem, ...]`
  - `decide(missing: Sequence[RequiredItem], user_turns: int, max_followups: int, token_capped: bool) -> Decision`
  - `apply_cap_floor(severity: str, missing_count: int) -> str`
  - `SAFE_FAILURE_LINE: str` (fixed string for the reply when the cap leaves gaps; says what could not be confirmed and that an in-person check is the safe choice; ends with the 911 line from `SAFETY_LINE` wording, defined here without importing `llm_agent`)

- [ ] **Step 1: Write the failing tests** in `test_triage_state.py`:
  - `test_required_items_universal_first_then_complaint_by_ctas_level`: for a real complaint code with `red_flags`, universal items (`item_id` starting `u:`) come first, complaint items (`c:<code>:<n>`) follow ordered by `ctas_level` ascending and de-duplicated by `followup_question`.
  - `test_unknown_or_empty_complaint_gives_universal_only` (Review Focus 3): `required_items("zzz")`, `required_items(None)`, `required_items("")` all return exactly the 8 universal items.
  - `test_verify_accepts_quote_found_in_patient_text`: normalisation-insensitive match (case, curly apostrophe, extra spaces).
  - `test_verify_rejects_quote_not_in_patient_text_even_if_in_assistant_text` (Review Focus 2): only `patient_texts` are searched.
  - `test_verify_ignores_malformed_reports` (Review Focus 1): `None`, a string, a list of non-dicts, a dict with a missing `quote`, an unknown `item_id`, a status other than `answered`/`declined`, duplicate ids (first valid one wins) all return an empty or reduced `KnownFacts` and never raise.
  - `test_regex_categories_mark_universal_items_answered_without_quote`: `regex_categories=["chest_pain"]` gives a `VerifiedFact` with `basis == "regex"` for `u:chest_pain`.
  - `test_declined_needs_quote_too`.
  - `test_decide_covered_classifies_on_turn_one`: no missing items, `user_turns=1` returns action `classify`.
  - `test_decide_asks_next_missing_in_order`.
  - `test_decide_at_cap_with_gaps` and `test_decide_token_cap_with_gaps` return `classify_with_gaps`; at the cap with no gaps returns `classify`.
  - `test_apply_cap_floor` (Review Focus 5): `routine` with gaps becomes `moderate`; `moderate`, `urgent`, `emergent` unchanged with gaps; any severity unchanged with `missing_count == 0`; an invalid severity string is returned unchanged.
- [ ] **Step 2:** Run `doppler run -- pytest backend/tests/services/test_triage_state.py -q`; expect FAIL (module missing).
- [ ] **Step 3:** Implement the interfaces above in `triage_state.py`. Item ids are `u:<category>` and `c:<nacrs_code>:<index>` where index is the position after de-duplication and ordering, so ids are stable for a fixed data file. Complaint lookup is by `nacrs_code`; load the data file once with a module-level cached loader. No logging, no I/O other than that load.
- [ ] **Step 4:** Run the tests; expect all PASS. Also run `doppler run -- pytest backend/tests/services/test_red_flags.py -q`; expect PASS (no change to `red_flags.py`).
- [ ] **Step 5:** `git add backend/services/triage_state.py backend/tests/services/test_triage_state.py` then `git commit -m "feat(triage): add the pure sufficiency state and stop rule"`.

### Task 2: Mode getter

**Files:** Modify `backend/config.py` (next to `red_flag_floor_mode`); test `backend/tests/test_config.py`.

**Interfaces:** Produces `triage_sufficiency_mode() -> str` returning `guard_mode("TRIAGE_SUFFICIENCY", "off")`.

- [ ] **Step 1:** Add `test_triage_sufficiency_mode_defaults_off_and_rejects_typos`: unset gives `off`; `enforce` and `shadow` pass through; `enfroce` gives `off`.
- [ ] **Step 2:** Run it; expect FAIL. **Step 3:** Implement. **Step 4:** Run it; expect PASS.
- [ ] **Step 5:** `git add backend/config.py backend/tests/test_config.py` then `git commit -m "feat(config): add the sufficiency mode flag, default off"`.

> **Review checkpoint 1** (Claude reads Tasks 1 and 2 against the spec before Task 3).

### Task 3: `report_facts` tool, prompt block, types

**Files:** Modify `backend/llm/tools.py`, `backend/llm/prompts.py`, `shared/types.ts`; tests in `backend/tests/llm/` (follow the existing test file for prompts and tools there).

**Interfaces:**
- Consumes: `UNIVERSAL_QUESTIONS` from Task 1.
- Produces: `REPORT_FACTS: ToolDefinition` with parameters `complaint_code` (string), `facts` (array of objects `{item_id, status, quote}`), `asking` (string, empty when not asking); all three required. `build_system_prompt(..., sufficiency: bool = False)`: when `True` appends a block listing the universal items (id and question), telling the model to call `report_facts` every turn with cumulative facts and a verbatim patient quote per fact, to name `complaint_code` from the codes it is given, and to ask only about a missing item. When `False` the returned text is byte-identical to today's. `shared/types.ts`: optional `SufficiencyDebug { covered: boolean; missing: string[]; asking: string | null; replaced_question: boolean }` on the triage response type.
- Check first that `llm/base.py` and the provider clients accept an array-of-objects parameter in `ToolDefinition.parameters`; if a provider adapter cannot translate it, stop and report (this is the known provider risk in the spec).

- [ ] **Step 1:** Write failing tests: `test_prompt_unchanged_when_sufficiency_off` (compare with a stored copy of the current output for `legacy` and `natural`), `test_prompt_lists_universal_items_when_on`, `test_report_facts_schema_requires_three_fields`.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement tool, prompt block (fixed text in `prompts.py`) and the type. **Step 4:** Run; expect PASS. Also run `doppler run -- pytest backend/tests/llm -q`.
- [ ] **Step 5:** `git add backend/llm/tools.py backend/llm/prompts.py shared/types.ts <test files>` then `git commit -m "feat(llm): add the report_facts tool and sufficiency prompt block"`.

### Task 4: Shadow wiring

**Files:** Modify `backend/services/llm_agent.py`; create `backend/tests/services/test_llm_agent_sufficiency.py`.

**Interfaces:**
- Consumes: Tasks 1 to 3. Produces a private helper `_sufficiency_view(report_args: dict | None, patient_texts: list[str], user_turns: int) -> tuple[KnownFacts, tuple[RequiredItem, ...], Decision]` on the agent module, used by Task 5.
- When the mode is `shadow` or `enforce`: offer `REPORT_FACTS` alongside the existing tools, build the prompt with `sufficiency=True`, parse any `report_facts` call (JSON in `tool_call["arguments"]`, same handling as `triage_response`; a JSON error counts as no report), and verify with `verify_facts(..., regex_categories=[f.category for f in flags])`.
- In `shadow`, log one `sufficiency_shadow` warning-level event per turn with `decision.action`, missing item ids, `asking`, `user_turns` and the fixed-turn path's actual action, and change nothing else.

- [ ] **Step 1:** Failing tests with a fake LLM client (follow the pattern in `tests/services/test_triage_eval.py` or the existing agent tests): `test_off_mode_never_offers_report_facts_and_prompt_unchanged`; `test_shadow_logs_decision_and_does_not_change_reply` (reply, severity and `user_turns` handling equal to `off` for the same fake responses).
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run these and `doppler run -- pytest backend/tests -q -k "agent or triage or chat"`; expect PASS.
- [ ] **Step 5:** `git add backend/services/llm_agent.py backend/tests/services/test_llm_agent_sufficiency.py` then `git commit -m "feat(triage): log the sufficiency decision in shadow mode"`.

### Task 5: Enforce (Tier 1, Claude)

**Files:** Modify `backend/services/llm_agent.py`; extend `test_llm_agent_sufficiency.py`; modify `docs/API.md`.

**Interfaces:** Consumes Tasks 1 to 4. Changes, only when mode is `enforce`:
1. **Gate:** in the `triage_response` branch replace `below_min_turns and not is_emergency and not force` by `decision.action == "ask" and not is_emergency and not force`. The suppressed call returns a follow-up (rule 4 below), never the generic line.
2. **Question choice:** the follow-up text is the model's text only when its `asking` equals `decision.next_item.item_id`; otherwise `decision.next_item.question`. Set `replaced_question` accordingly in the `SufficiencyDebug` field of the result dict. A model `asking` for an item already verified is counted in the log event `sufficiency_reask_blocked`.
3. **Generic paths:** the three generic-line returns in `_run` return the `next_item.question` (or, when nothing is missing, run classification) instead of the fixed generic strings.
4. **Cap with gaps** (`classify_with_gaps`): after the severity is validated, `severity = apply_cap_floor(severity, len(decision.missing))`; when raised, the patient reply appends `SAFE_FAILURE_LINE` and the string is included in `capped_reply_fingerprint()` so the eval manifest hash covers it.
5. Emergency bypass, the red-flag floor path and the token-cap template path are unchanged and still run first.

- [ ] **Step 1:** Failing tests (fake client): `test_enforce_classifies_on_turn_one_when_all_items_reported_with_valid_quotes`; `test_enforce_suppresses_classification_when_items_missing_and_asks_fixed_question`; `test_enforce_never_shows_generic_line` (three fake responses that today hit the generic paths); `test_enforce_replaces_reask_of_answered_item`; `test_provider_without_report_facts_asks_until_cap_and_never_ends_routine` (Review Focus 4); `test_cap_with_gaps_raises_routine_to_moderate_and_appends_line`; `test_cap_with_gaps_keeps_urgent_and_emergent` (Review Focus 5); `test_emergent_bypasses_gate_with_gaps`; `test_off_mode_still_uses_min_turns` (regression).
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement the five changes. **Step 4:** Run the file and the Task 4 command; expect PASS. **Step 5:** Document the optional `sufficiency` field and the flag in `docs/API.md`, then `git add backend/services/llm_agent.py backend/tests/services/test_llm_agent_sufficiency.py docs/API.md` and `git commit -m "feat(triage): enforce the sufficiency stop rule behind the flag"`.

> **Review checkpoint 2** (Claude diffs against the spec: gate replaced, no generic line, cap rule, flag off byte-identical).

### Task 6: Gate-1 checker

**Files:** Create `backend/scripts/symptom_eval/sufficiency_checks.py`; test `backend/tests/scripts/test_sufficiency_checks.py`.

**Interfaces:**
- Consumes: saved conversation records the runner writes (Task 8); `paired_stats.mcnemar_exact`, `paired_bootstrap_diff`.
- Produces: `@dataclass(frozen=True) GateOneResult(passed: bool, failures: tuple[str, ...], under_triage_only_enforce: int, under_triage_only_baseline: int, bootstrap_low: float, bootstrap_high: float)` and `evaluate_gate_one(baseline: Sequence[ConversationRecord], enforce: Sequence[ConversationRecord], seed: int) -> GateOneResult`. `ConversationRecord` (frozen dataclass in the same file): `vignette_id: str, repeat: int, expected: str, final_severity: str | None, generic_line_shown: bool, reask_count: int, ended_routine_with_missing: bool`.
- Rules from the spec, as code: fail if any enforce record has `generic_line_shown`, `reask_count > 0` or `ended_routine_with_missing`; fail if an enforce emergent vignette does not end `emergent`; fail if under-triage is worse (more enforce-only under-triages than baseline-only); records pair by `(vignette_id, repeat)` and a missing pair raises. The thresholds are the owner's open decision 2: take them as parameters with the spec's proposed defaults, do not hard-code a pass line.

- [ ] **Step 1:** Failing tests for each failure reason and for a clean pass, using small hand-made records. **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5:** `git add backend/scripts/symptom_eval/sufficiency_checks.py backend/tests/scripts/test_sufficiency_checks.py` then `git commit -m "feat(eval): add the sufficiency safety gate checks"`.

### Task 7: Code arm for elicitation, kappa, grounding reuse

**Files:** Create `backend/scripts/symptom_eval/elicitation_code_arm.py`; test `backend/tests/scripts/test_elicitation_code_arm.py`.

**Interfaces:**
- Consumes: `checklists_lay/*.json` items (`feature_id`, `first_person_phrasing`, `reveal_only_if_asked`), the patient turns of a conversation.
- Produces: `code_arm_elicited(item: dict, patient_turns: Sequence[str]) -> bool` (deterministic, no model: a disclosed feature counts when the normalised patient turns contain every number and at least half of the content words, minus stop words, of `first_person_phrasing`; builder may tighten but must keep it deterministic and documented in the module docstring); `cohens_kappa(a: Sequence[bool], b: Sequence[bool]) -> float` (returns 1.0 when both arms are constant and equal); `disagreements(a, b, ids) -> list[str]` for the manual read.
- Scope: patient-answerable items only, using the same filter `elicitation_coverage.py` uses for its 35.5% figure; reuse that filter, do not copy it.

- [ ] **Step 1:** Failing tests: phrasing with a number is matched only when the number appears; paraphrase with the content words matches; unrelated text does not; `cohens_kappa` on a hand-computed example (state the value in the test); `disagreements` lists the differing ids.
- [ ] **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS.
- [ ] **Step 5:** `git add backend/scripts/symptom_eval/elicitation_code_arm.py backend/tests/scripts/test_elicitation_code_arm.py` then `git commit -m "feat(eval): add the deterministic elicitation arm and kappa"`.

### Task 8: A6 runner and report

**Files:** Create `backend/scripts/symptom_eval/sufficiency_run.py`; test `backend/tests/scripts/test_sufficiency_run.py`; modify `CHANGELOG.md` (one Sprint 26 line: sufficiency built behind the flag, off by default).

**Interfaces:**
- Consumes: the existing conversation runner (`conversation_runner.py`), `cli.py` conventions, Tasks 6 and 7, the Sprint 25 summary checks (`tests/services/test_summary_*` helpers) for gate 3.
- Produces: a CLI `python -m scripts.symptom_eval.sufficiency_run --vignettes lay --repeats K --out <dir> [--dry-run]` that runs baseline (`TRIAGE_SUFFICIENCY=off`) and `enforce` on the same vignettes, repeats, model and prompt hash, writes records, then writes `report.md` with: gate 1 result, gate 2 (judge arm via `elicitation_coverage`, code arm, kappa, disagreement list), gate 3 (grounding failures), cost per conversation with the paired interval, turns to sufficiency, pass^k. Resumable, detached-run friendly (prints one summary line), parallel arms capped at 6 workers, simulator on the claude CLI per the existing convention.
- `--dry-run` uses recorded fixtures and a fake client and makes no paid call; this is what the test covers.

- [ ] **Step 1:** Failing test `test_dry_run_writes_report_with_all_three_gates_and_no_network` (assert no HTTP, report contains the gate headings and the cost line). **Step 2:** Run; expect FAIL. **Step 3:** Implement. **Step 4:** Run; expect PASS; then run `doppler run -- pytest backend/tests -q` and report the totals.
- [ ] **Step 5:** `git add backend/scripts/symptom_eval/sufficiency_run.py backend/tests/scripts/test_sufficiency_run.py CHANGELOG.md` then `git commit -m "feat(eval): add the sufficiency pass/fail runner"`.
- [ ] **Step 6 (do not run in this plan):** the paid run of A6 needs the owner's approval, the production provider confirmed (spec risk), and a `shadow` week first. Stop and report here.

> **Review checkpoint 3** (Claude reads Tasks 6 to 8; reads the report format; no paid run).

## Self-review notes
- Spec coverage: required set, state, stop rule, safe failure, no generic line, flag, boundaries (Tasks 1 to 5); gates 1 to 3 and reported metrics (Tasks 6 to 8); limits and risks are covered by Review Focus 1 to 5 and the provider check in Task 3. Persistence and complaint modifiers are non-goals and have no task.
- Changed from the spec's first text, now in the spec: cumulative reporting, so no stored state; the prompt lists only the universal items.
- Skills that shaped it: clean-architecture (pure core, outward wiring), pragmatic-programmer (contract on quotes, flag as reversibility, tracer order: core before wiring), clean-code (small functions, behaviour-named tests), ddia-systems (stateless rebuild, safe failure direction).
