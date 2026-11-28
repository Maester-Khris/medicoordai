# Summary Relevance Guards Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stop the situation summary from showing negated, history-only, over-reaching or wrong-parent citations, without touching triage, the shared matcher, the data file, element IDs, the API contract or the UI.

**Architecture:** One new pure module (`summary_relevance.py`) refines the verified pairs between `verify` and render. `candidates_for` gets a whole-word guard of its own. The extract prompt gets two rules. The render step cleans one label. `verify` and its failed-check list are untouched.

**Tech Stack:** Python 3.11, pytest, Pydantic (existing). No new dependency. Python only via `/home/niki/Documents/workenv/pydev`, env via `doppler run --project medicoord --config eval --`.

**Spec:** `docs/superpowers/specs/2026-11-25-summary-relevance-guards-design.md` (read it and `2026-11-23-situation-summary-design.md` first). Worktree `/tmp/s2-spec`, branch `tmp/agy-summary-r2`.

## Global Constraints
- No edits to `graph/static_provider.py`, `triage/resources/symptom_triage_data.json`, element IDs, `shared/types.ts`, `routers/`, `webapp/`, migrations, or the fixed wording constants in `summary_render.py` (`_CLAIM_PREFIX`, `_COT_NOTE`, `_CLOSING_TEMPLATE`); the wording fingerprint test must stay green unchanged.
- Flag `SITUATION_SUMMARY_ENABLED` stays off at deploy; with it off nothing here runs.
- No new failed-check name, no new event, no new Python dependency.
- Commits: conventional, one line, no AI attribution; each commit message is proposed to the user first; never commit to `main` or `preview`; no push.
- Live runs (Task 5) are announced with their call count first, run detached, Groq free tier only.

## Review Focus
- `I haven’t had any diarrhea.` (curly apostrophe) must be dropped, same as the straight one.
- A complaint-level pair with no shared word (`I've been throwing up` on Vomiting) must be kept untouched: downgrade applies to indicators only.
- When every pair is dropped the outcome is "no block" (`SummaryOutcome(None, None, None)`), not the fallback line.
- Two indicator pairs that downgrade to the same complaint give one pair, and the cap of 3 still holds.
- A quote made only of short or stop words must not crash the overlap test (it counts as sharing nothing).
- `candidates_for` with a complaint name containing punctuation (`Chest pain (cardiac features)`) still matches on its aliases.

---

### Task 1: Whole-word candidate guard

**Files:** Modify `backend/services/ctas_elements.py` (`candidates_for`, line 88); Test `backend/tests/services/test_ctas_elements.py`.

**Interfaces:** Produces `candidates_for(user_texts: Sequence[str]) -> list[Element]` unchanged in signature. New private `_names_for(code: str) -> tuple[str, ...]` returning the complaint's normalised name and aliases, read from the same data file `all_elements` already loads (cached). `StaticLookupProvider` is not touched.

- [ ] **Step 1: Write failing tests** in `test_ctas_elements.py`: `test_a_crash_does_not_offer_rash` (`candidates_for(["She's out cold after a car crash."]) == []`); `test_a_real_rash_still_offers_rash` (`candidates_for(["I have a skin rash on my arm"])[0].id == "708"`); `test_police_does_not_offer_lice` (`candidates_for(["the police came"]) == []`); `test_a_punctuated_complaint_still_matches` (`candidates_for(["cardiac chest pain"])[0].id == "003"`).
- [ ] **Step 2: Run** `pytest tests/services/test_ctas_elements.py -q`. Expected: the first and third FAIL.
- [ ] **Step 3: Implement.** After `match_complaint` returns the entry, keep it only if at least one of `_names_for(code)`, normalised like the matcher (`re.sub(r"[^a-z0-9\s]", " ", s.lower()).strip()`), appears in the joined normalised patient texts with a regex boundary `(?<![a-z0-9])name(?![a-z0-9])`; otherwise return `[]`. Aliases shorter than 4 characters are ignored, as the matcher does.
- [ ] **Step 4: Run** the same command. Expected: PASS, and the existing 165/591 and ID-snapshot tests still pass.
- [ ] **Step 5: Commit** (message proposed first): `fix: offer a complaint to the summary only when its name appears as a whole word`.

### Task 2: The refine module

**Files:** Create `backend/services/summary_relevance.py`; Test `backend/tests/services/test_summary_relevance.py`.

**Interfaces:** Consumes `VerifiedPair(element_id: str, quote: str)` from `services.summary_checks` and `Element` from `services.ctas_elements`. Produces `refine(pairs: Sequence[VerifiedPair], elements: Mapping[str, Element]) -> tuple[VerifiedPair, ...]`. Pure: no model, no I/O. Module constants: `_NEGATION_CUES`, `_HISTORY_CUES`, `_STOP_WORDS`, `_CUE_WINDOW = 4`.

Rules (exact): tokenise the quote with `re.findall(r"[a-z0-9]+", text.lower().replace("’", "").replace("'", ""))` so `haven’t` becomes `havent`. Content words of an element = tokens of its complaint name plus, for an indicator, its wording, with digit-only tokens, anything inside brackets, tokens under 4 letters and stop words removed, each cut to its first 5 letters. **Drop** a pair when a content word of its element appears in the quote and a negation cue (no, not, never, denies, denied, without, none, and the apostrophe-free forms havent, hasnt, dont, doesnt, didnt, isnt, wasnt) sits within 4 tokens before it, or a history cue (before, previously, "history of", "in the past", "used to", "years ago") sits within 4 tokens on either side. **Downgrade** an indicator pair that shares no content word with its quote to `Element.complaint_id`. Complaint pairs are never downgraded. Then de-duplicate by element id (keep the first) and keep at most 3.

- [ ] **Step 1: Write failing tests** with the real quotes (`E = all_elements()`): `test_a_denied_symptom_is_dropped` (`("254", "I haven’t had any diarrhea.")` and the straight-apostrophe form give `()`); `test_past_history_is_dropped` (`("351", "I've had depression before. I'm not thinking of hurting myself. I'm not on any medication for it.")` gives `()`); `test_an_indicator_with_no_shared_word_becomes_its_complaint` (`("257.2", "I'm drenched in sweat.")`, `("257.5", "I feel a little woozy.")`, `("257.1", "He's breathing very fast, about 46 breaths a minute.")`, `("257.4", ...)` each give element `"257"`; `("254.1", "Yes, the child is very lethargic. ...")` gives `"254"`); `test_a_complaint_pair_is_kept_untouched` (`("257", "I've been throwing up.")`, `("405", "My daughter has been having a seizure for over half an hour!")` unchanged); `test_an_indicator_that_shares_a_word_is_kept` (`("852.2", "She has an itchy rash with red spots on her hands and feet.")` stays `852.2`, documented in the test as the known limit, comment `# known limit: shared word "rash"`); `test_two_downgrades_to_one_complaint_give_one_pair`; `test_the_cap_is_three_pairs`; `test_a_quote_of_only_short_words_does_not_crash`; `test_empty_input_gives_empty_tuple`.
- [ ] **Step 2: Run** `pytest tests/services/test_summary_relevance.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `refine` and its private helpers (`_tokens`, `_content_stems`, `_cue_near`, `_shares_wording`) per the rules above, in that file only; helpers short and named for what they decide, constants named, a docstring line saying why dropping is the safe direction (showing less never misleads).
- [ ] **Step 4: Run** the same command. Expected: PASS.
- [ ] **Step 5: Commit** (proposed first): `feat: add the summary relevance guard that drops negated pairs and downgrades unsupported indicators`.

### Task 3: Wire it in, and the prompt rules

**Files:** Modify `backend/services/situation_summary.py` (`build_prompt` instructions; `build_summary`, after `verify`); Modify `backend/tests/services/test_situation_summary.py`.

**Interfaces:** Consumes `refine` (Task 2). `build_summary` signature unchanged.

- [ ] **Step 1: Write failing tests**: `test_a_denied_symptom_gives_no_block` (texts `["I have cardiac chest pain", "I haven't had any diarrhea."]`, model returns the diarrhea quote on element `254`; note `254` must be offered, so use a text whose matched complaint is Diarrhea: texts `["diarrhea since monday", "I haven't had any diarrhea."]`; expect `out.summary is None` and `out.failed_check is None`); `test_an_unsupported_indicator_is_shown_as_its_complaint` (the existing happy path with `003.1`, expect `evidence[0].element_id == "003"` and `source_url is None`); `test_the_prompt_tells_the_model_to_cite_only_what_the_patient_states` (the prompt contains the two new rules' fixed sentences below).
- [ ] **Step 2: Update the existing test that this change invalidates:** in `test_situation_summary.py`, `GOOD` cites `003.1` (indicator "Shock") for the quote "cardiac chest pain that started", which now correctly downgrades to `003`; change the assertion on line 33 to `"003"` and say why in a one-line comment. No other existing test changes.
- [ ] **Step 3: Run** `pytest tests/services/test_situation_summary.py -q`. Expected: the three new tests FAIL.
- [ ] **Step 4: Implement:** in `build_prompt` add exactly two rules after "Use only the listed element ids.": `- Cite an indicator only when the patient's own words state it; otherwise cite the complaint itself.` and `- Never cite a symptom the patient denies or mentions only as past history.` In `build_summary`, after `result.ok`, call `pairs = refine(result.pairs, all_elements())`; if empty return `SummaryOutcome(None, None, None)`; render `pairs`.
- [ ] **Step 5: Run** `pytest tests/services -q` then the full backend suite with `doppler run --project medicoord --config eval -- pytest -q`. Expected: PASS; the wording fingerprint test unchanged.
- [ ] **Step 6: Commit** (proposed first): `feat: apply the relevance guard to the situation summary and tell the model to cite only what the patient states`.

### Task 4: Label cleanup

**Files:** Modify `backend/services/summary_render.py` (`render_verified`, the indicator in `source`); Test `backend/tests/services/test_summary_render.py`.

**Interfaces:** Produces `_clean_indicator(indicator: str) -> str` (strips a leading level digit and spaces, `^\d+\s+`).

- [ ] **Step 1: Write failing test** `test_a_leading_level_digit_is_not_shown_to_the_patient`: render an element whose indicator starts with a digit (use the id of a real `"2 Hemodynamic compromise"` indicator from `003`, found via `all_elements()` in the test) and assert the `source` contains `“Hemodynamic compromise”` and not `“2 `. Add `test_clean_indicator_leaves_other_labels_alone` (`"Shock"` unchanged).
- [ ] **Step 2: Run** `pytest tests/services/test_summary_render.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** `_clean_indicator` and use it only where the indicator is put in `source`. Constants and the fingerprint are not touched.
- [ ] **Step 4: Run** the same command. Expected: PASS including the fingerprint test.
- [ ] **Step 5: Commit** (proposed first): `fix: hide the raw level digit from indicator labels in the summary source`.

### Task 5: Proof (announce each run first; none of this is committed)

**Files:** Modify `backend/scripts/summary_eval.py` (untracked, stays uncommitted): add `--seed INT` (default 7) used for the spot-check shuffle and `--spot-name` (default `spot_check_20.json`). Output under `artifacts/2026-11-24-summary-eval/` (new subfolder `after-guards/`).

- [ ] **Step 1: Announce** the re-run (about 300 provider calls, Groq free tier, detached) and wait for the user's go.
- [ ] **Step 2: Run** the 54 vignettes with the guards on into `after-guards/` with `--seed 11 --spot-name spot_check_fresh_20.json` (pydev, Doppler eval config, `nohup` wrapper with a `[DONE rc=…]` marker; check with `pgrep` and the results file after launch and every 5 minutes). If `RateLimitError` returns at once, stop and report.
- [ ] **Step 3: Gemini review** of the fresh 20 with the same rubric and prompt builder used on 2026-11-25 (scratchpad `spotcheck_prompt.md` generator), `agy --model gemini-4-argon-high --print`, report to `after-guards/spot_check_gemini_report.md`; then the user reviews the same file.
- [ ] **Step 4: Apply the bars** (user-approved): zero negation or history pairs and zero wrong-parent pairs in the fresh 20; at least half of the indicator pairs still shown rated AGREE; verify rate and no-candidate share reported with no target. Report the table against the earlier run (verify 9/25 original, 11/25 lay).
- [ ] **Step 5: Re-run** the invariance test (in the backend suite) and the 7-sentinel nightly gate with the flag on (announced; `gate.sh` from the scratchpad of the 2026-11-25 session, recreate if gone). Expected: PASS, 7 of 7.
- [ ] **Step 6: Report** to the user. Changelog items for the user to add: the known limits (shared-word indicators such as "rash", downgraded citations lose their page link), the unfixed substring bug in the shared matcher (root fix deferred), citation precision/recall still deferred.

---
**Self-review:** every design section maps to a task (prompt and wiring T3, module T2, candidate guard T1, label T4, proof T5). Names are consistent (`refine`, `_clean_indicator`, `_names_for`). The spec said `refine(pairs, user_texts)`; the plan uses `refine(pairs, elements)` because the cues need only the quote and the elements, and the spec is updated to match.

---
**Amendment 2026-11-26:** Task 2's "Downgrade" rule is replaced by "drop" (see the amendment in the design document).
