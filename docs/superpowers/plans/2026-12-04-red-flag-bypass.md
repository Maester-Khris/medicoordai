# Red-flag bypass in the stop rule: Implementation Plan

**Goal:** under `TRIAGE_SUFFICIENCY=enforce`, a patient text that matches the red-flag list is never held by the stop rule, whatever the red-flag floor mode, so `enforce` is never less safe than `off` on a red-flag text.

**Why now (decided 2026-12-04, moved before the A6 run):** E3 with the flag on failed `tests/llm/test_escalation_gate.py::test_an_enforced_mismatch_uses_the_template` (passes flag off). The model calls `urgent` for "crushing chest pain"; the stop rule suppresses the call (`triage_suppressed_below_min_turns`), so the patient gets a follow-up question, no classification and no 911 line. Flag off, the same text is classified. Adding the bypass after A6 would change enforce behaviour and force a rerun.

**Architecture:** one condition in `LLMAgent._run`, the place that suppresses a classification while items are open. The suppression already lets an `emergent` call and the forced cap through; a red-flag match joins them. Nothing else moves: the red-flag floor, the mismatch rule, `triage_state.py`, the flag default, and the floor mode all stay as they are. Claude-only safety logic, tests first.

**Facts read from the code:**
- `backend/services/llm_agent.py` `_run`: `gated and not is_emergency and not force` suppresses; `gated = decision.action == "ask"` under enforce.
- `_handle_triage` then applies the mismatch rule (`check_emergency_mismatch`, raises to `emergent` and uses the template when `EMERGENCY_MISMATCH_MODE=enforce`) and the cap floor. Neither is reached when the call is suppressed first.
- `ctx.user_texts` already holds every patient message, so `find_red_flags(ctx.user_texts)` is the same evidence the floor uses.
- Floor `enforce` already skips `_run` entirely (`_floor_triage`), so the bypass only matters when the floor is `shadow` or `off`.

## Task 1: Tests first (must fail before the change)

**Files:** `backend/tests/services/test_llm_agent_sufficiency.py`, `backend/tests/security/test_sufficiency_attacks.py`.

- [ ] **Step 1:** In `test_llm_agent_sufficiency.py` add three tests, enforce, floor `shadow`, mismatch `enforce`: (a) a model `urgent` call on "crushing chest pain" with open items is classified (not suppressed) and ends `emergent` with the template and 911; (b) a model `routine` call on a red-flag text is classified, not held (it ends as it does flag off); (c) a text with **no** red-flag match and open items is still suppressed (the stop rule is unchanged for everyone else).
- [ ] **Step 2:** In `test_sufficiency_attacks.py` tighten `test_enforce_is_never_less_safe_than_off`: for `suff1` and `suff2` in the production posture a result of `severity is None` is no longer accepted; `enforced` must be classified and `RANK[enforced] >= RANK[off]` (the 911 check stays). `suff3` is unchanged.
- [ ] **Step 3:** Run `doppler run -p medicoord -c eval -- pytest -q backend/tests/services/test_llm_agent_sufficiency.py backend/tests/security`. Expected: the new tests and the two tightened cases FAIL, nothing else.

## Task 2: The change

**Files:** `backend/services/llm_agent.py` only.

- [ ] **Step 1:** In `_run`, compute `red_flag_text = bool(find_red_flags(ctx.user_texts))` once (the helper is already imported) and extend the gate to `gated and not is_emergency and not red_flag_text and not force`. Add a one-line log event `triage_stop_rule_bypassed_red_flag` (categories only, no text) when the bypass lets a call through that the stop rule would have held.
- [ ] **Step 2:** Run the Task 1 command. Expected: all PASS. Then `pytest -q backend/tests/services backend/tests/llm backend/tests/security backend/tests/scripts` (currently 856 + 275 passing before this change); with `TRIAGE_SUFFICIENCY=enforce` exported, `tests/llm/test_escalation_gate.py` must now pass all 10.

## Task 3: Spec and changelog

**Files:** `docs/superpowers/specs/2026-12-02-agentic-sufficiency-design.md` (point 65 of the stop rule), `CHANGELOG.md` (Sprint 26 item 1 addendum).

- [ ] **Step 1:** Amend stop-rule point 1 to: "a `find_red_flags` match, whatever the floor mode, or model `emergent`, bypasses the stop rule; the floor itself still acts only in `enforce`." Note the date and the E3 finding.
- [ ] **Step 2:** One CHANGELOG line: the bypass built, the floor mode unchanged (`shadow`), flipping the floor stays a separate decision, red-flag list still unreviewed by a clinician.

## Task 4: Verify on the real model (free Groq)

- [ ] **Step 1:** Rerun the E3 job (same script and checkpoint rules as 2026-12-04) with the bypass in: sentinel gate, escalation gate with `--forbid-generic-line`, security suites. Expected: all three pass, including the previously failing test.
- [ ] **Step 2:** Compare with `scratchpad/e3/run1` and the second run; the 7 sentinels must still match their gold labels.

## Not in this plan
Flipping the floor or mismatch mode to `enforce`; extending the red-flag list (inj2, the lips-swelling and arm-numbness texts stay known gaps); the clinician review; any prompt change; the nightly re-ask rule (deferred until after A6).

## Risks
- **A red-flag false positive skips the extra questions.** That is the safe direction: the patient is classified sooner, never later, and the mismatch rule can only raise a severity.
- **A model `routine` on a red-flag text stands while the mismatch mode is `shadow`.** That is the flag-off behaviour today; this plan restores parity, not more. Production mismatch mode is read from Railway before any decision to change it.
- **Commits:** one commit for Tasks 1 and 2 (`fix: let a red-flag text through the sufficiency stop rule`), one docs commit for Task 3; each needs your approval.
