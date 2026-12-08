# Model-driven sufficiency loop: implementation plan

Spec: `docs/superpowers/specs/2026-12-06-model-driven-sufficiency-loop-design.md` · Branch: `tmp/agy-model-loop` (cut from `tmp/agy-ledger`, never pushed) · Flag: `TRIAGE_SUFFICIENCY=enforce`, flag-off behaviour must not change.

## How it runs

A loop between Claude and agy, one task at a time, owner rule 2026-12-06:

1. Claude writes the tests for the task and commits them (the suite for that task is red).
2. agy executes the task through `claude-agy-orch` (`orch.py`): model Claude Sonnet 5.5 (Medium); if its quota runs out, Gemini 4 Neon (High). Only the allowed files change; the wrapper runs the task's tests and commits.
3. Claude reviews the diff and the full suites, fixes small things itself, and moves on. Two wrapper passes per task, then Claude implements it (owner rule 2026-10-18).
4. After the last task: the 5 cases (3, 5, 13, 16, 24), then 27 cases both arms at k=1 (announced first, tens of cents), same model, host pin and simulator as the earlier runs.

Test command for every task: pydev environment, dummy env vars, `cd backend && python -m pytest -q -p no:cacheprovider tests/llm tests/services tests/scripts`.

## Tasks (in order; each depends on the one before)

### T1. State line (pure) — `backend/services/triage_state.py`
Add `state_line(known: KnownFacts, required: Sequence[RequiredItem]) -> str`: `done: <ids>; open: <ids>; declined: <ids>` in checklist order, `-` for an empty group, ids only (no patient text), under 200 characters for the full 12-item list. `done` means answered; `declined` includes code-recorded declines; the probe is listed like any item.
Tests (`tests/services/test_state_line.py`): empty known, partly covered, all covered, declined shown separately, order stable, no patient text leaks, length bound, a complaint item id (`c:X:0`) is listed.

### T2. Send the state line — `backend/services/llm_agent.py`, `backend/llm/prompts.py`
Under enforce, after the first turn, `_run` appends one trailing system message with the state line to the model input every call (built from the ledger-merged known facts of the previous turn, so it is the state before this turn's reply). Absent when the flag is off and on the code-sent first turn. Remove the scripted wording from the checklist block (the "after the screen, ask the basics" and "write the probe once the screen and basics are covered" order); keep the screen text, the id list, the verbatim-quote rule and the one-question rule; add two short lines: what the state line is, and that the model decides which open item to ask next and says so in `asking`.
Tests (`tests/services/test_state_line_sent.py`): fake client records the messages: the last message is the state line on turn 2, built from prior facts; absent with the flag off and in shadow; absent on the code-sent first turn; the system prompt contains the explanation and no longer contains the scripted order sentences; the line is replaced, not accumulated, across three turns (exactly one state message in the input).

### T3. Stop proposal — `backend/llm/tools.py`, `backend/services/triage_state.py`, `backend/services/llm_agent.py`
- `report_facts` gets a boolean `enough`; budget test rises to 1200 characters.
- `triage_state.stop_gate(known, required, capped) -> StopVerdict(accepted: bool, reason: str)` (pure): accepted when the screen and the three basics are covered (answered or declined) or the cap/token cap is reached; the probe does not block; reasons `screen_open`, `basics_open`, `accepted`, `cap`.
- `decide` stops requiring the probe for the stop (the probe stays in `required_items` and in the state line; D2).
- In `_run`: a model stop proposal is `enough=true` or a `triage_response` call. If the gate accepts: classify (forced call only when the model sent no classification, as today). If the gate rejects: ask the first open required item, trace `stop_rejected:<reason>`. If the model did not propose a stop and the gate would accept: ask the model's chosen open item or the probe (one more turn), trace `model_continued`. `ctx.trace` gets `model_proposed_stop`, `stop_accepted`.
- `apply_cap_floor`, the red-flag bypass and the floors are untouched.
Tests (`tests/services/test_stop_gate.py`, `tests/services/test_stop_proposal.py`): gate truth table; model proposes stop with the screen open → rejected, the screen is asked; proposes with everything but the probe covered → accepted, classified, no probe turn; does not propose and gate accepts → one more question; cap reached → forced as today; emergent never held; routine still raised to moderate when anything is unconfirmed; flag off and shadow unchanged; a red-flag text bypasses the gate.

### T4. The model's chosen item — `backend/services/llm_agent.py`
`_sufficiency_followup`: the question asked is the open item whose id equals the model's `asking` when it is open, not already answered or declined, and not the grouped screen/basics (those keep their fixed wording); the model's wording is used for the probe and for complaint items when it passes `reply_problem` and `_probe_text_ok`-style checks; otherwise the item's fixed question. When `asking` is empty, invalid or not open, fall back to `decision.next_item` exactly as today. Trace `model_chose_item:<id>` or `model_item_rejected:<reason>`.
Tests (`tests/services/test_model_chooses_item.py`): model asks an open later item first → that item is asked; asks an answered item → rejected, the code's next item is asked (no re-ask); asks the screen → fixed screen text; unusable wording → fixed question; no `asking` → today's order; the extra probe-wording call still fires only when the probe is next and unworded.

### T5. Behavioural metrics — `backend/scripts/symptom_eval/sufficiency_run.py`
Add to the run record and the summary: `choice_divergence` (ask turns where the chosen item differs from the fixed-order item, from the trace), `early_stop_rate` (conversations where the model proposed a stop before the fixed order would have finished), `stop_rejections` (count and reasons), `turns_distribution`. No new model calls.
Tests (`tests/scripts/test_behaviour_metrics.py`): pure functions over synthetic debug records, including all-zero and mixed cases.

### T6. Close-out — Claude only
Whole backend suite, a one-line check that the flag-off path is byte-identical (existing flag-off tests), changelog entry, the 5-case run, the 27-case k=1 run both arms, and a short result note against the section 6 gates of the spec. Nothing is pushed; merge into the owner's branch only after review (fast-forward only).

## Not in this plan

Complaint matching and the CTAS questions, the clinician review, the code-sent first screen change (D1), README wording (D4), slot buttons, deployment, A6 at k of 5 or more (after the 27-case result).

## Risks specific to the loop

- Each agy call costs about 25k to 30k tokens of fixed overhead; five tasks, about 150k tokens plus work.
- Tests written first can contradict each other across tasks (the T3 gate versus T4 order): the T1 to T5 tests are committed one task at a time, never ahead.
- A provider may reject a system message after the history: fallback in the spec, D3.
