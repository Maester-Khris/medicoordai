# Summary Indicator Evidence Rules (step 4) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:executing-plans (recommended here) or superpowers:subagent-driven-development, task by task.

**Status:** approved by the owner on 2026-11-26, plan and rule table as written.

**Goal:** show an indicator only when the quoted words meet a written rule for that indicator.

**Architecture:** one new pure module holds the rule table and the matcher. The relevance guard calls it in place of the shared-word test. An indicator with no rule is hidden.

**Tech Stack:** Python 3.11, pytest, standard library only. No model call, no new dependency.

**Spec:** `docs/superpowers/specs/2026-11-25-summary-relevance-guards-design.md` (with its 2026-11-26 amendment).

**Skills that shaped it:** clean-architecture (rules are pure, no I/O, called by the guard); pragmatic-programmer (one table is the only place a rule lives; an empty table turns indicators off); clean-code (one public function, named constants); test-driven-development (tests first).

## Will not change
Prompt (the old one stays), complaint selection, `symptom_triage_data.json`, the shared matcher, element ids, severity and triage, API, events, UI, flag default (`SITUATION_SUMMARY_ENABLED` stays off), complaint pairs. No second model call.

## Global Constraints
- The rule reads the quote only. Support elsewhere in the message does not count.
- Every part of a rule must be met. In doubt, hide.
- No breathing-rate, pulse or temperature thresholds (they depend on age). A pain rating is the one number used.
- Python only through the pydev environment; tests with `doppler run --project medicoord --config eval -- pytest`.
- Commits need the owner's approval; one line, conventional.

## Draft rule table (owner approves; a clinician should review)
These are text rules, not clinical definitions. Phrase lists are a starting set. The 8 names with a rule are the ones with a "show" label; they cover about 349 of 591 elements. All other indicators (including Looks septic, Moderate respiratory distress, Petechial rash) are hidden.

| Indicator | The quote must state |
|---|---|
| Shock | at least 2 of 3: cold or clammy skin; passing out, about to pass out or collapsing; weak or faint pulse |
| Hemodynamic compromise | racing or pounding heart AND fainting, nearly passing out, or dizzy on standing |
| Fever, immunocompromised | fever or a stated temperature AND chemotherapy, organ transplant, immunosuppressant, or weakened immune system ("steroid" alone does not count) |
| Altered level of consciousness (GCS 10 - 13) | confused, muddled, disoriented, does not know the day or place, very drowsy, hard to wake, or dozing off mid-sentence |
| Unconscious (GCS 3-9) | will not or cannot wake, unresponsive, or not responding |
| Acute central severe pain (8-10) | pain AND a rating of 8, 9 or 10 out of 10 (digits or words); any rating of 7 or lower in the same quote hides it |
| Bleeding disorder (life or limb threatening bleed) | heavy bleeding (pouring, gushing, soaking) AND uncontrolled (will not stop, or soaking again within minutes). Follows the D05 owner decision; name is ambiguous |
| Severe respiratory distress | only one or two words at a time, cannot speak in full sentences, or fighting for every breath |

**Hide in all cases** if the quote:
- denies the evidence (a denial word within 4 words before the matched phrase, in the same clause). Words inside the phrase ("won't wake", "doesn't know what day") do not count. The old "worst/ever/this" exemption does not apply to evidence;
- is past or resolved: "earlier", "at first", "when I first", "yesterday", "used to", "years ago", "previously", "history of", "fine now", "awake now", "stopped";
- is hypothetical: "if", "might", "worried", "afraid".

These cue lists are blunt on purpose. They will hide some true statements. "won't stop" in the bleeding rule is part of the evidence and is not the resolved cue "stopped".

## Review Focus
1. A denied sign ("I'm not confused") must be hidden, even with "this" or "ever" in the clause.
2. A resolved event ("he wouldn't wake earlier but he's fine now") must be hidden.
3. A hypothetical ("I'm worried I might pass out and my skin goes cold") must be hidden.
4. A lower pain rating beside a high one ("it was a nine, now it's a two") must be hidden.
5. Curly apostrophes must behave like straight ones.

**Known limit, not solved here:** the matcher cannot tell who a sentence is about ("my mum is on chemotherapy and I have a fever"). It stays a documented gap and must be in the unseen test.

---

### Task 1: The evidence module

**Files:** Create `backend/services/summary_evidence.py`; Test `backend/tests/services/test_summary_evidence.py`.

**Interfaces:** Produces `states_indicator(indicator: str, quote: str) -> bool` and `clean_indicator(indicator: str) -> str` (moved from `summary_render._clean_indicator`; `summary_render` imports it, so "1 Shock" and "Shock" share one rule). Pure. The rule table is a module constant keyed by cleaned name.

- [ ] **Step 1: Write the failing tests**
```python
@pytest.mark.parametrize("name,quote", [
    ("Altered level of consciousness (GCS 10 - 13)", "I feel really muddled right now."),
    ("1 Shock", "I'm bleeding heavily, my skin is cold and clammy, and I feel like I'm about to pass out."),
    ("Unconscious (GCS 3-9)", "He won’t wake up at all, even when I shout and pinch him hard."),
    ("Fever, immunocompromised", "I'm on chemotherapy right now, and since this cut I've had a fever of 38.9."),
])
def test_a_quote_that_states_every_part_matches(name, quote):
    assert states_indicator(name, quote)

@pytest.mark.parametrize("name,quote", [
    ("Altered level of consciousness (GCS 10 - 13)", "I'm not confused about any of this."),
    ("Unconscious (GCS 3-9)", "He wouldn't wake up earlier but he's fine now."),
    ("Shock", "I'm worried I might pass out and my skin goes cold."),
    ("Acute central severe pain (8-10)", "The pain was a nine out of ten, now it's a two out of ten."),
    ("Shock", "His pulse is quick and very faint."),
    ("Fever, immunocompromised", "I'm not on chemotherapy but I have a fever."),
    ("Petechial rash", "She has an itchy rash with red spots on her hands and feet."),
])
def test_denied_past_hypothetical_partial_or_unruled_is_hidden(name, quote):
    assert not states_indicator(name, quote)
```
- [ ] **Step 2: Run** `pytest tests/services/test_summary_evidence.py -q`. Expected: FAIL, module missing.
- [ ] **Step 3: Implement** the two functions and the table above.
- [ ] **Step 4: Run** the same command. Expected: PASS.

### Task 2: Use it in the guard, and pin the 47 labels

**Files:** Modify `backend/services/summary_relevance.py` (replace `_shares_wording`; delete what becomes unused), `backend/services/summary_render.py`; Create `backend/tests/fixtures/summary_indicator_dev_labels.json` (rows of `row`, `element_id`, `quote`, `label` from `dev_labels.json`; test-case text only); Modify `backend/tests/services/test_summary_relevance.py`.

**Interfaces:** Consumes `states_indicator`. `refine` signature unchanged. Complaint pairs keep the current denial and history check.

- [ ] **Step 1: Write the failing test:** for every fixture row, `bool(refine([VerifiedPair(element_id, quote)], E)) == (label == "show")`, reporting all mismatched row ids in the failure message. Change `test_an_indicator_that_shares_a_word_is_kept` to expect `()` for `852.2` (labelled hide).
- [ ] **Step 2: Run** `pytest tests/services -q`. Expected: FAIL (today 34 of 47 match).
- [ ] **Step 3: Implement** the swap.
- [ ] **Step 4: Run** the full suite. Expected: PASS.

**Pass bar:** no "hide" row kept, at least 5 of 11 "show" rows kept, at least 90% (43 of 47) correct.
**Moving away:** a "hide" row or a Review Focus case survives, or an indicator needs a phrase that matches only one labelled quote. Then remove that indicator's rule (it becomes hidden); do not add a special case.

### Task 3: Check against saved model answers, and record

**Files:** artifacts only for the check; amend the design document with the rule table.

- [ ] **Step 1:** rerun `artifacts/2026-11-26-indicator-panel/step2/offline_check.py` (no provider call). Expected: 0 guard-created pairs. List every indicator now shown, with its quote, for the owner to read.
- [ ] **Step 2:** run the full suite. Expected: PASS.
- [ ] **Step 3:** propose commit messages and wait for approval.

## What passing does and does not prove
The rules are written while looking at the 47 labels, and 8 of the 11 "show" rows were drafted by the plan's author. A high score is expected and is **only a regression check**. It says nothing about new conversations.

**Step 5 (separate, not in this plan):** unseen cases, written and frozen by someone who has not seen the rule table, labelled before the first run. Bars from the approved roadmap: at least 85% of shown indicators supported, at least 25% of supported ones kept, none alarming, delay within 2.7 s. The full 54-case run and the nightly gate also remain. The flag stays off until all of this passes and a clinician has been asked about the rules.

**Cost:** 0 provider calls for Tasks 1 to 3.

---
## Amendment 2026-11-26: changes after the independent review (all make the rules hide more)
The code in `services/summary_evidence.py` is authoritative. Differences from the table and cue list above:
- A denial anywhere earlier in the sentence counts (no 4-word window; a comma no longer ends it), as does "free",
  "not really" or "not at all" right after the phrase. Added "neither", "nor", "nothing". Every apostrophe shape counts.
- A question hides. More past, resolved and hypothetical cues, including "was", "were", "ago", "may", "could".
- Fever, immunocompromised needs the word "fever" (not "hay fever"); a stated temperature alone no longer counts.
- Pain: any other number from 0 to 7 anywhere in the quote hides it; a denied rating does not count.
- Consciousness: "confused about/which..." and "don't know where <a place>" do not count. Unconscious: "not responding
  to ..." and "can't wake up" without a person do not count. Bleeding: the heavy word must belong to the blood.
  Severe distress needs "one or two words at a time".

**Open after the review:** the matcher still shows wrong pairings on wordings it was not written for (8 of 9 fresh
probes, `artifacts/2026-11-26-indicator-panel/step4/fresh-probe.txt`). Do not enable indicators on this basis.

**Decision 2026-11-26 (after this plan):** all indicators are turned off through the empty `ENABLED_INDICATORS` set.
