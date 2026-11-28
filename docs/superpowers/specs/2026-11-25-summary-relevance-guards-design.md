# Situation summary: relevance guards (design)

Status: draft for approval, 2026-11-25. Builds on `2026-11-23-situation-summary-design.md`. Lives on `tmp/agy-summary-r2`, summary code only, flag `SITUATION_SUMMARY_ENABLED` stays off at deploy.

## Intent and why
The 20-pair human/Gemini spot check (2026-11-25) rated 10 pairs AGREE, 4 WEAK, 6 DISAGREE. Complaint-level pairs were fine (10 of 12 AGREE); indicator-level pairs were not (0 of 8 AGREE). The deterministic checks only prove a quote is real and an ID is valid, so they cannot catch a real quote paired with the wrong element. Trust is the product, so the block must not show a pairing the patient could read as wrong or alarming.

Causes seen: (1) negated or past-history quotes matched to a positive element (pairs 7, 10); (2) the model is offered one complaint's indicators and cites severe ones on weak words (pairs 3, 6, 11, 12, 16, 20); (3) the shared matcher is a raw substring test, so "crash" matched "rash" and offered Rash's elements (pair 18); (4) a raw label artifact, "1 Shock" (pair 16).

## Goals, non-goals, anti-goals
Goals: no negated or history-only quote is shown; an indicator is shown only when the quote shares its wording, otherwise its parent complaint is shown; a crash does not offer Rash; labels read cleanly; the change is measured by a fresh 20-pair sample.
Non-goals: fixing the shared matcher, the data file or the element IDs (the root matcher fix is deferred and goes in the changelog); citation precision/recall (still deferred); a second model call.
Anti-goals: anything that changes behaviour with the flag off, adds a failure kind or migration, or makes the model's free text reach the user.

## Constraints (user, 2026-11-25)
The existing system is not modified: no edits to `StaticLookupProvider`, `symptom_triage_data.json`, element IDs, triage, the API contract, the events or the UI. Changes stay in the new summary modules. Option A chosen: keep indicators (and their page links) but show one only when the quote states it.

## Approaches considered
1. Prompt only: smallest, but soft and unobservable. 2. **Prompt plus deterministic guards (chosen):** same prompt rules, plus pure checks the model cannot skip. 3. Prompt plus a second model call as judge: best on meaning, but breaks the one-extra-call rule and adds cost and latency; dropped. Chosen by the user on 2026-11-25.

## Design
1. **Prompt (`build_prompt`, `situation_summary.py`).** Add rules: cite an indicator only when the patient's words state it, otherwise cite the complaint itself; never cite a symptom the patient denies or mentions only as past history. Fixed-order JSON and all existing rules unchanged.
2. **New pure module `services/summary_relevance.py`, called by `build_summary` after `verify` succeeds and before render.** `verify` and its failed-check list are untouched (no new failure kind). Function `refine(pairs, elements) -> tuple[VerifiedPair, ...]` (it needs only the quote and the element table; history cues such as "before" count on either side of the matched word, because "I've had depression before" puts the cue after it):
   - *Negation/history drop:* a pair is dropped when a negation cue (no, not, n't, never, denies, without) or a history cue (history of, in the past, used to, years ago, previously) sits within three words before a content word of the cited element's complaint name or indicator, in the quote. The cue list is a named constant. Other pairs are kept.
   - *Indicator downgrade:* for an indicator element, if the quote shares no content word with the indicator wording (leading level digit and bracketed codes removed, stop words and words under 4 letters ignored, 5-letter prefix compare as a cheap stem), the pair is replaced by its parent complaint element (`complaint_id`, always among the offered candidates). Downgraded pairs lose the page link, which is the cost of option A.
   - Pairs are then de-duplicated by element and capped at 3. If none remain, the outcome is the existing "no block" (`SummaryOutcome(None, None, None)`).
3. **Candidate guard (`ctas_elements.candidates_for`).** After `match_complaint`, keep the complaint only if one of its aliases or its name appears as a whole word in the patient texts (regex word boundary, same normalisation); otherwise return no candidates. This needs read access to the aliases, which `candidates_for` takes from the raw data file it already loads; `StaticLookupProvider` is not touched.
4. **Label cleanup (`summary_render.py`).** A `_clean_indicator` helper strips a leading level digit from the indicator in the source text only. The fixed-wording constants and fingerprint do not change.

## Known limits (recorded, to go in the changelog)
Lexical overlap is crude: "itchy rash with red spots" still passes as "Petechial rash" because the word rash is shared (pair 5). Lay wording for an indicator with no shared word is downgraded to the complaint, which is safe but unlinked. The shared matcher still has the substring bug for triage; only the summary is guarded.

## Tests first (written by Claude, forged inputs, no model)
One test per pair class from the spot check, using the real quotes: pairs 7 and 10 (dropped), 3, 6, 12, 16, 18 and 20 (downgraded or no candidate), a pair that must survive (pair 8 "throwing up" on the Vomiting complaint, and an indicator whose wording the quote shares), pair 5 recorded as a known miss, duplicates and the 3-pair cap, "no pairs remain gives no block", `candidates_for("…car crash…")` is empty and `candidates_for("skin rash")` is not, label cleanup of "1 Shock", the wording fingerprint unchanged, and the existing summary suites unchanged.

## Proof (all live runs announced first; Groq free tier)
Re-run the 54 vignettes (about 300 provider calls). Draw a fresh 20-pair sample with a new seed (the old 20 are known). Review it with Gemini under the same rubric, then the user. Proposed bars, my proposal to be confirmed: zero negation or history pairs and zero wrong-parent pairs in the fresh 20; at least half of the indicator pairs still shown rated AGREE; verify rate and no-candidate share reported, no hard target; invariance test and the 7-sentinel nightly gate re-run and still pass.

## Left to the builder
Exact cue lists and stop words; helper names; whether the candidate guard reads aliases from the data file or a small accessor in `ctas_elements.py`.

## Amendment 2026-11-26: drop, do not downgrade (owner approved)
This replaces the "Indicator downgrade" rule and the matching sentences in Goals, Known limits and Tests. An indicator
whose quote shares no wording with it is now **dropped**; it is no longer replaced by its parent complaint. Reason:
replays showed the replacement creating new, unchecked pairings (a temperature quote under Cough / Congestion, "lips are
cracked" under Diarrhea), and moving denied signs ("I don't feel faint at all") under the parent. Known cost: some
summaries lose a pair or are not shown. Still open: the wording test itself, and denials of signs for an indicator
that is kept.

## Amendment 2026-11-26 (2): written evidence rules replace the wording test (owner approved)
The shared-word test matched 34 of 47 development labels; hiding every indicator matched 36. It is replaced by one
rule per indicator name in `services/summary_evidence.py`, which is the authoritative rule table (see the plan
`2026-11-26-summary-evidence-rules.md`). An indicator without a rule is hidden. Rules read the quote only and hide
denied, past, resolved and hypothetical statements. Passing the development labels is a regression check only: the
rules were written while looking at them. Known gap: a rule cannot tell who a sentence is about. Before the flag goes
on: unseen cases written by someone who has not seen the rules, the full 54-case run, the nightly gate, and a
clinician asked about the rules.

## Amendment 2026-11-26 (3): all indicators off (owner decision)
`ENABLED_INDICATORS` in `services/summary_evidence.py` is empty, so the summary shows no indicator. Reason: after the
review fixes, 8 of 9 new, deliberately hard wordings still showed a wrong indicator. The rules stay for experiments.
Consequence: no citation carries a manual page link. Complaint pairs are unchanged and have their own known errors
(a denied word such as "No cough" can select the complaint). The summary flag stays off.

## Amendment 2026-11-28: broad denial rule, hidden complaints, display names (owner approved)
The full 54-case run showed "No dizziness at all." cited as Vertigo: the denial check only looked next to a word
resembling the complaint name. Now a denial word in any clause of the quote drops the pair, with the same exceptions
(a lost function such as "isn't responding", and intensifiers such as "worst ever"). Accepted cost: quotes where the
denial word is part of the symptom ("almost no energy", "doesn't know what day it is") are dropped too; three
development labels are listed by name in the test. Revisit this before indicators come back.
Complaints 001, 002 (cardiac arrest), 652 (respiratory arrest) and 351 (depression, suicidal, self harm) are never
shown: naming them can alarm or read as a diagnosis. The broken names of 004, 005 and 007 are cleaned when
displayed; the data file is unchanged. Triage and the emergency message are unaffected.
