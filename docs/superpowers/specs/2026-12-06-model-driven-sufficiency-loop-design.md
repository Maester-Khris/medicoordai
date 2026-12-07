# Model-driven sufficiency loop: design spec

Date: 2026-12-06 · Sprint 26 · Status: draft, awaiting owner review · Flag: `TRIAGE_SUFFICIENCY=enforce` (extends it; flag-off behaviour unchanged)

## 1. Why

Sprint 26 set out to move the chat from a fixed multi-turn script to an agentic loop: the system is given a goal (enough information to classify safely) and moves toward it, with no forced start or stop. A 5-reasoner review (three models with read access to the code, one industry research run) and our own code read agree that the enforce path today is a **code-owned checklist with an LLM inside it**, not an agent:

- the first turn is sent from code with no model call (`_screen_from_code`);
- the next question is chosen by code (`decide().next_item`); the model's wording is used only when its `asking` equals the item code chose (`_sufficiency_followup`);
- the stop is decided by code (`decide`, `hard_force`); the model's own `information_sufficient` is collected and never read (only logged, `llm_agent.py`);
- the model never sees which items are verified, open or declined (the ledger and `verify_facts` live in code only);
- conversations are 3 turns in 27 of 27 runs: screen, probe, classify.

By the research's own test (control-flow owner, next-step decision, termination, state, tools, feedback) this is the **hybrid** class: code fixes the order and the stop rule, the model adapts a probe. That class is a defensible safety design. It is not what the sprint goal says, and the 27-case k=1 run shows the rigidity is not buying accuracy: exact severity 19/27 both arms, under-triage 8 against 5, +78% tokens.

## 2. Principle (the one rule everything below follows)

**Code owns the domain knowledge. The model owns the workflow.**

- Code keeps what is known and what is safe: the red-flag list and floor, the checklist items and their wording, fact verification (verbatim quote checked against the patient's text), the at-cap floor, the follow-up and token caps, the 911 rules, the template replies.
- The model decides: which open item to ask next, whether to ask at all, and when it has enough to stop.
- No clinical content moves to the model. The model never invents a question about a symptom's danger; it chooses among items code defines, or words an item code already allows (the probe).

## 3. Scope

In scope (all behind `TRIAGE_SUFFICIENCY=enforce`, tests first, Tier 1 safety work):

1. **State feedback.** One compact line added to the model's input each turn: verified, open, declined item ids, rebuilt from the ledger every turn (replaced, never accumulated). Example: `done: u:screen b:who; open: b:duration b:severity m:probe; declined: -`.
2. **`information_sufficient` is read.** It becomes a stop proposal. Code accepts it only when every gate holds (section 4). A rejected proposal records a reason in the trace.
3. **The model proposes the next item.** The model names the open item it wants to ask (`asking`, already restricted to checklist ids). Code validates that the item is open and not already answered, then sends the model's wording if it passes the existing reply checks, otherwise the item's fixed question. The fixed question order stays as the fallback when the model proposes nothing usable.
4. **First turn.** Owner decision D1 (section 7): keep the code-sent screen, or let the model start with the screen offered as an item.
5. **Agentic metrics** in the run records (section 6).

Out of scope (separate steps, do not mix):

- Complaint matching: giving the model the NACRS complaint codes so the CTAS follow-up questions (`c:<code>:<n>`) enter the checklist. Today the model is never given codes and `item_id` is restricted to the 12 fixed ids, so the enforce checklist is 8 universal signs, 3 basics and one probe, and the CTAS complaint questions are not in play.
- Clinician review of the red-flag list and the universal signs (known gap, tracked in the changelog).
- Slot buttons, natural wording, map navigation, deployment.

## 4. Stop acceptance rule (the safety core)

The model may propose a stop (`information_sufficient=true`, or a classification call) at any turn. Code accepts it only if **all** hold:

1. No red-flag regex match in the patient text that the model has not classified as emergent (existing bypass stays).
2. The universal screen is covered: answered by the patient, declined, or recorded as declined by code because it was asked (the existing `auto_decline_screen`, now applied when the screen appears in any earlier assistant message).
3. The three basics are covered, answered or declined, or the cap is reached.
4. The at-cap and unconfirmed-item floors (`apply_cap_floor`) are applied to the final severity exactly as today: routine raised to moderate when anything is unconfirmed, moderate raised to urgent when a life-threat item is unconfirmed, never lowered, never raised to emergent.

If a proposal is rejected, the next turn asks the first open required item (today's behaviour). Hard stops stay in code: the follow-up cap (5), the token cap, the red-flag floor. The model cannot lower a severity the floors raised, and cannot skip a required item except by proposing a stop that rule 2 and 3 allow.

What changes from today: the probe stops being a required item that always forces a turn. It becomes an item the model may ask, or skip by proposing a stop once rules 1 to 4 hold. This is the single change that can reduce turns below 3, and the one most likely to raise under-triage at first.

## 5. Interfaces

- `backend/services/triage_state.py`: `decide` returns `block_classify | allow_classify | force_classify` plus the open items, instead of `ask | classify` with one fixed next item; `required_items` unchanged; new `state_line(known, required)` pure function; `PROBE_ID` stays an item but is no longer required for the stop.
- `backend/services/llm_agent.py`: `_build_messages` adds the state line to the system or user input (one place); `_sufficiency_followup` accepts the model's proposed item when open and valid; `_run` records the model's stop proposal and the reason code accepted or rejected it; the `information_sufficient` argument is read in `_run`, not only logged.
- `backend/llm/prompts.py`: the checklist block explains the state line and the stop proposal in few words; the fixed-flow wording ("after the screen, ask the basics...") is removed so the model is not told a script.
- `backend/llm/tools.py`: `report_facts` gains one boolean, `enough` (the model's stop proposal each turn; it is the only way to carry the proposal, because the model sends `report_facts` alone on the turn where it would stop and `information_sufficient` lives in `triage_response`). `asking` already enumerates checklist ids. The schema size budget in `tests/llm/test_report_facts_ids.py` rises from 1100 to 1200 characters.
- Trace words (new, appended to `ctx.trace`): `model_proposed_stop`, `stop_accepted`, `stop_rejected:<reason>`, `model_chose_item:<id>`, `model_item_rejected:<reason>`, `state_line_sent`.
- `shared/types.ts` is unchanged (no API contract change).

## 6. Evaluation

Behavioural metrics, added to the run records and the summary (computed from the trace and the debug, no new model calls):

- `choice_divergence`: share of ask turns where the model's chosen item differs from the item the fixed order would have picked.
- `early_stop_rate`: share of conversations where the model proposed a stop before the checklist order would have finished.
- `stop_rejections`: count and reasons.
- `turns_distribution`: not a fixed 3.

Gates (unchanged from the A6 protocol, plus the behavioural ones):

- Under-triage not worse than the baseline by more than the confirmed +10 points at k of 5 or more; emergent cases never lowered by a stop acceptance.
- Zero generic lines; zero visible re-asks.
- `choice_divergence` above zero and `early_stop_rate` above zero (otherwise the model is not choosing and the change did nothing).
- Cost is reported, not a pass or fail criterion (owner decision 2026-12-06: the system is not commercial and accuracy comes first).

Run order: unit tests, then the same 5 cases (3, 5, 13, 16, 24), then 27 cases both arms at k=1, then A6 at k of 5 or more. Same model, host pin, simulator and settings as the earlier runs (one provider per comparison). Every paid run is announced first.

## 7. Open decisions for the owner

- **D1 (decided 2026-12-06).** Keep the code-sent first screen for the first iteration; revisit after the stop rule change is measured.
- **D2 (decided 2026-12-06).** The probe becomes optional once the gates hold.
- **D3 (decided 2026-12-06).** The state line goes in a trailing system message, so the system prompt prefix stays stable. If a provider rejects a system message after the history, append the line to the last user message instead (the facts are verified against the patient texts, not this message, so it cannot fake a quote).
- **D4 (open, owner: do nothing for now).** How to describe the result in the README before the measurements.

## 8. Risks

- More model control can raise under-triage at first. The floors, the verified facts and the red-flag bypass are the guard; the 5-case and 27-case runs are the check before any rollout.
- The model may propose a stop too early. Rule 2 and 3 of section 4 bound it; a rejected proposal costs one turn.
- The model may ignore the state line and re-ask. The ledger-based "never ask an answered item" check stays in code, so a re-ask is replaced by the fixed question for the next open item.
- The state line costs tokens each turn (estimated 40 to 100, constant size). It may remove the forced second classification call (about 1.4k tokens); unmeasured, to be confirmed in the 5-case run.
- Single simulator, k=1 runs and team-written labels cannot establish improvement. Only A6 at k of 5 or more can.
