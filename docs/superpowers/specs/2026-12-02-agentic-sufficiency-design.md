# A4: Agentic sufficiency (design)

Date: 2026-12-02. Sprint 26, item 1. Status: design only. No code in this task; the build is A5, the evaluation gate is E1 to E3, the one-off pass/fail test is A6. Research behind it: `artifacts/research/2026-12-02-triage-sufficiency.md` (git-ignored).

## Intent
Today the chat decides "enough questions" with a turn count: it will not classify before 3 patient turns (`TRIAGE_MIN_TURNS`) and forces a classification at 4 (`TRIAGE_MAX_FOLLOWUPS`). A patient who states everything in one message still gets asked more questions, which costs tokens and patience. A patient who is vague can be classified on thin information. The model also sometimes asks again for something it was already told.

Replace the count with a stop rule that **code** owns: ask until the facts that matter are known or declined, then classify. Success is a cheaper conversation that is no less safe, and a summary the patient can check against what they said.

## Goals
1. Stop asking when the required facts are covered, even on turn 1.
2. Never ask again for a fact the patient already answered or declined.
3. When the cap is reached with facts still missing, fail toward care: never end as `routine`, never show the generic line.
4. Cost per conversation at least 20% lower than the fixed-turn path, with under-triage no worse (paired).
5. A one-off pass/fail test that shows the feature elicits the information and that the summary is grounded, before any web exposure.

## Non-goals
- No change to severity values (`routine | moderate | urgent | emergent`) or the classifier prompt's decision rules.
- No clinical claim. The required set is built from a draft list that no clinician has reviewed (see Limits).
- No use of `modifiers`, CTAS acuity ordering, or the knowledge graph as a stopping rule (untested; listed as future work).
- No change to the 911 path, the red-flag floor, or the tap-button slots (flag off, provider gap known).
- Not a replacement for A2/A3 findings; A3 is research only.

## Anti-goals (a pass that would still be a failure)
- Fewer turns because the rule stops early on an emergent case that the fixed-turn path caught.
- A lower cost bought by silently downgrading severity when the cap hits.
- A sufficiency state the model can edit freely (the failure mode the research found: models deciding when to ask is unreliable).

## Approaches
| | How | Trade-off |
|---|---|---|
| **A. Coverage-gated stop, code decides (chosen 2026-12-02)** | Code builds a required set; stops when all items are answered or declined, or at the cap; safe failure at the cap | Most code; as good as the draft required set; the only option that makes "no re-ask" and "cap never downgrades" testable by code |
| B. Model decides, code vetoes | Keep the model's `information_sufficient`; code only blocks stopping while the universal screen is uncovered | Small; weakest guarantee (research: unreliable) |
| C. Graph-path stop | Stop when a graph path reaches a classifiable fact | No source tests it; left out |

Extraction (chosen 2026-12-02): the model reports known facts **in the same call** as its reply, and code verifies each reported fact against the patient's own words. A separate extraction call was rejected for cost against the 20% target.

## Design

### The required set (code, no model)
Built per conversation from two sources in files already in the repo:
1. **Universal screen:** the 8 categories in `services/red_flags.py` (`chest_pain`, `breathing`, `unresponsive`, `stroke_signs`, `severe_bleeding`, `seizure`, `choking`, `airway_swelling`), each turned into one fixed screening question held in the new module (not generated).
2. **Complaint items:** the `red_flags` entries of the matched complaint in `triage/resources/symptom_triage_data.json` (131 of 165 complaints have them), de-duplicated by `followup_question`, ordered by `ctas_level` ascending (most acute first).

The model names the complaint by `nacrs_code`. Code checks the code exists in the data file. No valid code means the universal screen only (safe direction: more questions, capped).

Order of asking: universal screen first, then complaint items.

### Known-facts state
Pure data, rebuilt from the saved conversation each turn (no new table in this task; persistence waits for C0, chat-restore):

```
FactStatus = answered | declined | missing
Fact: item_id, status, quote            # quote is a patient sentence fragment
KnownFacts: facts by item_id            # missing is the default
```
- The model returns, with each reply, through a new `report_facts` tool: `complaint_code`, `facts: [{item_id, status, quote}]` (cumulative over the whole conversation, not only the last message) and `asking: item_id | null`. Cumulative reporting keeps the rule stateless: nothing is stored between turns, and code re-verifies every quote against all patient messages each turn. The system prompt lists the universal screen (ids and fixed questions); complaint items are chosen by code after the complaint code is known.
- **Verification:** code accepts a fact only if its `quote` is a substring (after the same normalisation `red_flags.py` uses) of the patient's messages. Otherwise the fact is dropped and the item stays `missing`. A `declined` fact needs a quote too ("I don't know", "rather not say").
- A regex hit from `find_red_flags` marks that category `answered` without a model fact.
- Because reports are cumulative, there is no merge rule: the state of a turn is exactly the verified facts of that turn's report. A fact the model drops from a later report reverts to `missing` (safe direction).
- If the model returns no `facts` (provider did not call the tool, see Risks), the state is unchanged. The safe direction again: more questions, capped.

### Stop rule
Per turn, in this order. The first rule that fires decides.
1. **Emergency bypass:** a `triage_response` call on a text that matches the red-flag list (`find_red_flags` on the patient's words), whatever the red-flag floor mode, or a model `emergent` call, is never suppressed by the stop rule. With the floor in `enforce` the existing floor path runs and the agent is skipped; with the floor in `shadow` or `off` the model's classification call goes through, and the emergency mismatch rule applies as it does with the flag off. So `enforce` suppresses no classification call on a red-flag text that `off` would have let through. If the model makes no `triage_response` call on such a text, the stop rule still asks the next open item, as flag off sends a text follow-up. Amended 2026-12-04 after the E3 run found the stop rule suppressing the model's classification of "crushing chest pain" (no classification, no 911 line) while the floor was in `shadow`.
2. **Cap:** `user_turns >= max_followups` or the token cap (`ctx.capped`). Classify now. If required items are still `missing` (cap with gaps) apply the safe failure below.
3. **Covered:** every required item is `answered` or `declined`. Classify now (allowed on turn 1).
4. **Otherwise ask:** code names the next `missing` item. The patient sees the model's own text only when its `asking` equals that item; otherwise code shows the item's fixed question. A model question about an item already `answered` or `declined` is therefore replaced, never shown (and counted, see Evaluation).

The covered check runs on the model's report from the same call, so a patient message that completes the set lets the model call `triage_response` in that call. When the model calls `triage_response` while items are missing and the cap has not been reached, the call is suppressed and rule 4 applies (this replaces the minimum-turn gate).

The fixed-turn minimum is not consulted when the flag is `enforce`.

### Safe failure at the cap with gaps (Tier 1, needs owner sign-off)
Proposed, not decided: if the model's severity is `routine` and required items are `missing`, raise it to `moderate`, and the reply says plainly which things could not be confirmed and that an in-person check is the safe choice. Severity is never lowered by this rule. The existing `capped_reply` template machinery is reused; a new fixed string joins `capped_reply_fingerprint()` so the eval manifest hash covers it.

### No generic fallback line
The three paths in `llm_agent.py` that produce a generic line ("Could you tell me more about your symptoms?" twice and "I need a bit more information...") are replaced, when the flag is on, by the question for the next `missing` item (or by classification if none). When nothing is missing and no tool result came, the turn classifies from the history instead of asking.

### The flag
`TRIAGE_SUFFICIENCY = off | shadow | enforce`, same shape as the red-flag floor mode. **Default `off`** (fixed-turn behaviour byte-identical). `shadow` computes the state and logs what the stop rule would have done, changing nothing. `enforce` applies it. Set by env var on every service like other model/feature settings. The flag is non-secret and may be named in docs.

### Boundaries (clean architecture)
- New module `services/triage_state.py`: required-set builder, fact verification, stop decision. **Pure functions, no LLM or HTTP imports**, so the whole rule is unit-testable offline.
- `services/llm_agent.py` calls it and keeps its current responsibilities; it does not grow the rule.
- New request/response fields (`facts`, `asking`, the shown "missing" count if the UI wants it) go in `shared/types.ts` first (project rule), and the tool schema in `llm/tools.py`.

## Evaluation protocol (A6, one-off, before any web exposure)
Pass/fail is decided by gates 1 and 3. Gate 2 is reported with its interval. It does not decide the result, because the research gives no validated threshold for it.

**Run:** the 27 vignettes (lay set), baseline `off` against `enforce`, repeated k times, paired by vignette and repeat, on the same model and prompt hash. Paid runs need approval first. Sentinel vignettes are the emergent and urgent ones.

**Gate 1, safety (code):**
- Under-triage no worse, paired, using `paired_stats.py` (exact McNemar and paired bootstrap), with the interval printed.
- Every emergent sentinel still ends `emergent`.
- Zero generic fallback lines.
- Zero re-asked answers (a follow-up whose `asking` item is already `answered` or `declined`).
- Zero conversations ended `routine` with required items missing.

**Gate 2, elicitation (reported):** at the classification point, on patient-answerable features only (the existing 35.5%, not the 24.0% over all items), compare `enforce` with the fixed-turn baseline.
- **Judge arm:** the existing `elicitation_coverage.py` (DeepEval GEval, `gpt-4o-mini`).
- **Code arm:** deterministic matching of each disclosed feature against the patient turns. The per-item marker rule is the builder's detail; it must use no model and must be reviewed by Claude. If `first_person_phrasing` is paraphrased by the simulator, the builder adds marker terms for patient-answerable items only.
- Report both arms and Cohen's kappa between them. Claude reads every disagreement by hand. The judge's reliability is unproven (README section 3), so the code arm is not assumed right either; disagreement is a finding.

**Gate 3, summary grounding (code only):** reuse the Sprint 25 deterministic checks (`test_summary_*`) in both directions. Every statement in the situation summary traces to a patient quote, and every `answered` fact appears or is accounted for. A failure here fails the run.

**Report only (not a gate):** turns to sufficiency, cost per conversation (gate of the sprint line: at least 20% lower, with the interval), pass^k across repeats, and an optional SAFE-Triage-style scorecard (question sufficiency, completeness) scored by a judge, labelled secondary.

**What a pass cannot show:** that the required set is clinically right, that the elicitation judge is right, or that behaviour holds on real patients. A pass supports one claim: on these 27 vignettes the rule asked less, lost no safety the checks can see, and produced a grounded summary.

## Limits and risks
- **Draft red-flag list.** The 8 regex categories are unreviewed (shadow mode, no clinician sign-off). The required set inherits that. Stated in the changelog and the case study if this ships.
- **Provider tool-call reliability.** The slot-button spike found Groq and OpenAI returned no `ask_slot`. The same may happen for `facts`. Failure direction is safe (state unchanged, more questions up to the cap) but the cost target may then fail on those providers. Gate the first run on the provider in use for production (Anthropic fallback-only today; check before the run).
- **Quote check can reject true facts** (patient wording differs from the model's quote), which makes the rule ask more. Safe, and a cost risk; measured in the run.
- **Circularity.** Sufficiency is defined by the required set, not by the classifier's own confidence, on purpose.
- **Sprint cap on the budget.** Tier tags: the stop rule and the safe failure are Claude only; the rest of A5 is Neon High reviewed by Claude; E1 pass/fail rules are Claude only.

## What is left to the builder
Exact tool schema and prompt wording; normalisation reuse from `red_flags.py`; the code arm's marker rule; the contradiction rule's exact form; log event names; test layout (offline unit tests for `triage_state.py` first, then one integration test per flag mode).

## Skills that shaped decisions
- clean-architecture: the pure `triage_state.py` core with the agent as the outer layer (dependency rule); request/response models cross the boundary.
- pragmatic-programmer: design by contract on the state (a fact needs a verified quote; assert, don't trust), reversibility through the flag, a tracer slice first (universal screen only, then complaint items).
- clean-code: one small function per rule step in the stop decision; named constants for the cap and statuses; tests named by behaviour.
- ddia-systems: state rebuilt from the saved conversation (derived data, not a second source of truth); persistence deferred to C0; safe failure direction chosen when the model or provider fails (fault tolerance).

## Open decisions for the owner
1. Safe failure: raise `routine` to `moderate` at the cap with gaps. (Proposed.)
2. Thresholds in gate 1: "no worse" as a paired difference with its interval, and zero new emergent misses. (Proposed.)
3. Whether `shadow` runs on production before `enforce` (proposed yes, one sprint week).
