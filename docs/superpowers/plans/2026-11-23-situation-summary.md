# Situation Summary with Sources Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** After a triage classification is final, show a cited block ("what we understood from what you shared") built only from code-verified fields, behind a flag that is off at deploy.

**Architecture:** One extra JSON-only model call (no tools) on the final triage turn proposes quote and element-ID pairs. Pure functions verify every field against the conversation, the closed set of CTAS elements, the decided severity and the red-flag floor. The backend renders all text from verified data through fixed templates; any failed check yields a fixed fallback line. Quote and source come first, the claim sentence follows (cite, then claim).

**Tech Stack:** Python 3.11, FastAPI, Pydantic, pytest (backend); React 18, TypeScript strict, vitest (webapp); poppler `pdftotext` for the one-off page script.

**Spec:** `docs/superpowers/specs/2026-11-23-situation-summary-design.md`

## Global Constraints

- Severity values only: `routine | moderate | urgent | emergent`.
- Types in `shared/types.ts` before any code that returns them; Pydantic models for bodies; type hints on every signature; `docs/API.md` updated.
- Flag `SITUATION_SUMMARY_ENABLED` is off when unset (same shape as `SLOT_BUTTONS_ENABLED`); with it off the response is identical except `summary: null`.
- The model's text never reaches the user: every rendered string comes from the patient's own message slice, the CTAS data, or fixed templates.
- The floor (`RED_FLAG_FLOOR_MODE`) and mismatch check stay `shadow`; the summary's floor check is read-only and does not depend on that mode.
- No paid or provider calls without announcing first (Groq free tier, budget low). No Supabase. Python only through `/home/niki/Documents/workenv/pydev`; env through `doppler run --project medicoord --config dev_personal --`. Run long jobs detached with a summary line.
- Public text (docs, commits, changelog): no secret or key variable names. No AI mention in commits. Conventional commits, one logical change each; the user approves every message. Never commit to `main` or `preview`. Do not edit `CHANGELOG.md` (the user does).
- After code changes run `graphify update .`.
- Test command, from `backend/`: `source /home/niki/Documents/workenv/pydev/bin/activate && pytest <path> -q`. Webapp, from `webapp/`: `npx vitest run <path>` and `npx tsc -b`.

## Review Focus

- A patient quote with curly quotes, an em dash or extra spaces still verifies, and the rendered text is the patient's original characters. (Task 2)
- A quote that occurs twice in the messages renders the first occurrence and never crashes. (Task 2)
- Decided severity below the floor (floor in shadow) gives the fallback line, not a cited block. (Task 2, Task 5)
- Timeout, provider error, open breaker, capped or low-room conversation, or no matched complaint: reply and triage fields unchanged, `summary` null, no call made where the spec says skip. (Task 4, Task 5)
- Emergent block: closing line says 911 first, no 211 anywhere in the block, no word like "may have". (Task 3)

## File Structure

- Create `backend/services/ctas_elements.py`: the closed set, element IDs, candidate selection, verified page lookup. One responsibility: what CTAS elements exist and where they live.
- Create `backend/scripts/build_ctas_element_pages.py` and generated `backend/triage/resources/ctas_element_pages.json`.
- Create `backend/services/summary_checks.py`: pure parse and verify; no client, no config.
- Create `backend/services/summary_render.py`: fixed wording and the renderer.
- Create `backend/services/situation_summary.py`: prompt, the injected-call orchestration, timeout.
- Modify `backend/models.py`, `shared/types.ts`, `backend/config.py`, `backend/graph/static_provider.py`, `backend/services/llm_agent.py`, `backend/routers/chat.py`, `docs/API.md`.
- Create `webapp/src/components/triage/SituationSummary.tsx` (+ test); modify `ChatPanel.tsx`.
- Task 8 (cuttable): `migrations/postgres/versions/20261124_0008_summary_events.py`, `backend/services/guest_store.py`, `backend/models.py`, `backend/routers/demo.py`.
- Tests: `backend/tests/services/test_ctas_elements.py`, `test_summary_checks.py`, `test_summary_render.py`, `test_situation_summary.py`, `backend/tests/llm/test_summary_wiring.py`.

---

### Task 1: Closed set of CTAS elements and the verified page map

**Files:**
- Create: `backend/services/ctas_elements.py`, `backend/scripts/build_ctas_element_pages.py`, `backend/triage/resources/ctas_element_pages.json`
- Modify: `backend/graph/static_provider.py`
- Test: `backend/tests/services/test_ctas_elements.py`

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) class Element`: `id: str`, `kind: Literal["complaint", "indicator"]`, `complaint_id: str`, `complaint_name: str`, `indicator: str | None`, `ctas_level: int | None`, `source: str`, `source_pages: str`.
  - `def all_elements() -> dict[str, Element]` (756 entries, built once, cached).
  - `def candidates_for(user_texts: Sequence[str]) -> list[Element]`: the matched complaint element plus its indicators, at most 20 elements, file order; empty list when no complaint matches.
  - `@dataclass(frozen=True) class ElementPage`: `url: str`, `label: str`.
  - `def element_page(element_id: str) -> ElementPage | None`.
  - `StaticLookupProvider.match_complaint(self, texts: Sequence[str]) -> dict | None` (public): the entry of the longest alias matched across all texts.

- [ ] **Step 1: Write the failing tests** in `test_ctas_elements.py`: `test_the_set_is_165_complaints_and_591_indicators` (counts by kind); `test_ids_are_nacrs_code_and_nacrs_code_dot_position` (`all_elements()["003"].kind == "complaint"`, `"003.1"` is the first indicator, "Shock"); `test_the_id_snapshot_is_frozen` (SHA-256 of the sorted `(id, indicator, ctas_level)` lines equals a constant in the test, with a message telling the editor to update the constant deliberately); `test_candidates_for_a_chest_pain_message_start_with_the_complaint` (`candidates_for(["I have chest pain and feel faint"])[0].kind == "complaint"`); `test_no_match_gives_no_candidates` (`candidates_for(["hello there"]) == []`); `test_every_page_entry_is_a_real_element_with_a_sane_page` (each key in `all_elements()`, `1 <= pdf_page <= 79`, a recorded `source_sha256` of 64 hex chars); `test_a_cot_complaint_has_no_page_and_an_element_without_an_entry_returns_none`.
- [ ] **Step 2: Run** `pytest tests/services/test_ctas_elements.py -q`. Expected: FAIL (module missing).
- [ ] **Step 3: Implement** `ctas_elements.py` reading `triage/resources/symptom_triage_data.json` (same path logic as `static_provider.py`) and `ctas_element_pages.json`. Add `match_complaint` to `StaticLookupProvider` using its existing `_find_all_matches` per text. `element_page` builds the URL `https://ctas-phctas.ca/wp-content/uploads/2018/05/participant_manual_v2.5b_november_2013_0.pdf#page={pdf_page}` and the label `CTAS Participant Manual v2.5b, page {pdf_page} of the PDF`; the JSON stores only `{element_id: {"pdf_page": int}}` plus top-level `source_sha256` and `source_file`.
- [ ] **Step 4: Implement the script** `build_ctas_element_pages.py <pdf_path> <out_json>`: for each indicator of the 157 participant-manual complaints (complaints get no page), normalise (lowercase, non-alphanumerics to spaces, collapse spaces) the indicator wording (leading level digit removed, at least 8 characters) and record the first PDF page (via `pdftotext -f N -l N`) containing it. Elements not found get no entry. COT 2012 complaints never get an entry. Print: complaints that can link, indicators verified of total, SHA-256 of the PDF. Exits non-zero if the PDF's SHA-256 differs from `0812385d15865a8e…` prefix recorded in the script header (full hash copied from the run).
- [ ] **Step 5: Run the script once** against `artifacts/ctas/participant_manual_v2.5b_november_2013_0.pdf` (it lives in the main checkout, not in the worktree); commit the generated JSON. Report the printed coverage numbers in the task summary for the user's changelog.
- [ ] **Step 6: Run** `pytest tests/services/test_ctas_elements.py -q`. Expected: PASS.
- [ ] **Step 7: Commit** (message proposed to the user first): `feat: add the closed set of CTAS elements and a verified manual page map`.

### Task 2: Pure checks

**Files:**
- Create: `backend/services/summary_checks.py`
- Test: `backend/tests/services/test_summary_checks.py`

**Interfaces:**
- Consumes: `find_red_flags` from `services.red_flags` (caller passes the boolean, this module does not import it).
- Produces:
  - Pydantic `RawPair(quote: str, element_id: str)` and `ModelOutput(evidence: list[RawPair], severity: str)` with `extra="ignore"`.
  - `def parse_output(raw: str) -> ModelOutput | None` (JSON object, surrounding code fences tolerated; anything else `None`).
  - `@dataclass(frozen=True) class VerifiedPair`: `element_id: str`, `quote: str` (the patient's original characters).
  - `@dataclass(frozen=True) class CheckResult`: `ok: bool`, `failed_check: str | None`, `pairs: tuple[VerifiedPair, ...]`.
  - `def verify(output: ModelOutput, user_texts: Sequence[str], valid_ids: Collection[str], offered_ids: Collection[str], decided_severity: str, floor_active: bool) -> CheckResult`.
  - Failed check names (closed, exported as `FAILED_CHECKS: tuple[str, ...]`): `unparseable`, `oversize`, `quote_not_found`, `quote_size`, `too_many_pairs`, `duplicate_quote`, `markup_or_url`, `id_not_in_set`, `id_not_offered`, `severity_mismatch`, `below_floor`. `unparseable` and `oversize` (raw output over 2000 characters) are reported by the caller of `parse_output`; `verify` reports the rest.

- [ ] **Step 1: Write the failing tests**, each with forged output, each asserting `ok is False` and the exact `failed_check` unless noted: quote not in any patient text; quote present only in an assistant turn (the function receives patient texts only, so the test passes the assistant text separately and confirms it is not accepted); quote spanning two patient messages; quote of 2 words and of 26 words (`quote_size`); 4 pairs; duplicate quote; a quote containing `<b>` and one containing `https://x.y`; ID `999.9` (`id_not_in_set`); a real ID not in `offered_ids`; model severity `urgent` vs decided `moderate` (`severity_mismatch`); decided `moderate` with `floor_active=True` and model severity `moderate` (`below_floor`); happy path (`ok`, pairs returned); `test_curly_quotes_dash_and_spacing_still_verify_and_return_the_original_slice` (patient text `I’m  having chest pain – bad`, model quote `i'm having chest pain - bad`, returned quote equals the patient's original characters); `test_a_quote_that_occurs_twice_returns_the_first_occurrence`; `test_extra_fields_and_a_canary_in_the_output_are_ignored` (canary only in a field outside `evidence`, assert it appears in no `VerifiedPair`); `test_unparseable_raw_is_none` (empty, prose, a JSON array).
- [ ] **Step 2: Run** `pytest tests/services/test_summary_checks.py -q`. Expected: FAIL.
- [ ] **Step 3: Implement** the module. Normalisation: NFKC, `casefold`, map curly quotes and en/em dashes to ASCII, collapse whitespace; letters and digits are never dropped. Build an index map from the normalised string back to offsets in the original so the original slice can be returned. Word count by whitespace split, 3 to 25 words, at most 3 pairs. Markup uses the same pattern as `_MARKUP_TAG` in `services/triage_eval.py` (import it, do not copy); URL = `https?://` or `www.` in the normalised quote. Verify runs checks in the order of the failed-check list and stops at the first failure.
- [ ] **Step 4: Run** the tests. Expected: PASS.
- [ ] **Step 5: Commit**: `feat: add the deterministic checks for the situation summary`.

### Task 3: Contract, wording and renderer

**Files:**
- Modify: `shared/types.ts`, `backend/models.py`
- Create: `backend/services/summary_render.py`
- Test: `backend/tests/services/test_summary_render.py`

**Interfaces:**
- Consumes: `VerifiedPair`, `Element`, `element_page`, `all_elements`.
- Produces: in `shared/types.ts` (first) and as Pydantic in `models.py`:
  `SummaryEvidence { quote, source, source_url: string | null, source_note: string | null, claim, element_id }`, `SituationSummary { kind: 'verified' | 'fallback', severity: Severity, evidence: SummaryEvidence[], closing: string }`, and `ChatMessageResponse.summary: SituationSummary | null`.
  `def render_verified(pairs: Sequence[VerifiedPair], severity: str, emergent_opener: str) -> SituationSummary`; `def render_fallback(severity: str, emergent_opener: str) -> SituationSummary`; `def summary_wording_fingerprint() -> str`.

- [ ] **Step 1: Add the types** to `shared/types.ts` and the matching Pydantic models to `models.py` (with `Severity` as the existing `Literal`). Run `npx tsc -b` from `webapp/`: PASS.
- [ ] **Step 2: Write the failing tests**: `test_a_linked_element_renders_quote_then_source_url_then_claim` (fields in the dataclass-to-dict order quote, source, source_url, claim; `source_url` ends with `#page=<n>`; `source` is `CTAS Participant Manual v2.5b, page <n> of the PDF` plus the indicator in curly quotes); `test_an_unlinked_element_shows_the_data_citation_and_no_url` (`source_url is None`); `test_a_cot_element_adds_the_cot_note` (`source_note == "From the COT 2012 document, no online reference yet"`); `test_claim_names_the_complaint` (`"So we looked at the warning signs for: Chest pain (cardiac features)"`); `test_fallback_has_no_evidence_and_the_fixed_closing` (`"Based on what you shared, we assessed this as moderate."`); `test_emergent_closing_says_911_before_any_211_and_the_block_has_no_211`; `test_no_rendered_string_contains_diagnosis_words` over all severities (`may have`, `likely`, `diagnos`, `probably`); `test_the_wording_fingerprint_is_stable` (constant hash, same pattern as `test_emergency_wording`).
- [ ] **Step 3: Run**: FAIL. **Step 4: Implement** the renderer. All strings are module constants; the closing for emergent is the standard closing followed by the `emergent_opener` passed in by the caller (avoids importing `llm_agent`).
- [ ] **Step 5: Run**: PASS. **Step 6: Commit**: `feat: add the summary contract and its fixed wording`. The fixed strings are reviewed by the user before the flag is turned on (Task 9 gate).

### Task 4: Extract call and orchestration

**Files:**
- Create: `backend/services/situation_summary.py`
- Modify: `backend/config.py`
- Test: `backend/tests/services/test_situation_summary.py`, `backend/tests/test_config.py`

**Interfaces:**
- Consumes: Tasks 1 to 3.
- Produces:
  - `config.situation_summary_enabled() -> bool`, `config.summary_timeout_seconds() -> float` (default 4.0, `env_float` if it exists, else parse with a minimum).
  - `@dataclass(frozen=True) class SummaryOutcome`: `summary: SituationSummary | None`, `rejected_check: str | None`, `skipped: str | None` (`"no_candidates"`, `"timeout"`, `"error"`).
  - `async def build_summary(*, user_texts: Sequence[str], severity: str, floor_active: bool, complete: Callable[[str], Awaitable[str]], emergent_opener: str, timeout: float) -> SummaryOutcome`.
  - `def build_prompt(user_texts: Sequence[str], severity: str, candidates: Sequence[Element]) -> str`.

- [ ] **Step 1: Write the failing tests** with a fake `complete`: valid JSON for a chest-pain conversation gives `kind == "verified"`; a forged failing output (any one from Task 2) gives `kind == "fallback"` and `rejected_check` set; `complete` that sleeps past a short timeout gives `summary None, skipped "timeout"`; `complete` that raises gives `skipped "error"`; a conversation with no matched complaint gives `skipped "no_candidates"` and `complete` is **never called**; empty `evidence` with otherwise valid output gives `summary None` (nothing to cite); `test_the_prompt_contains_only_patient_text_candidates_and_the_decided_severity` (assistant text and unrelated element IDs absent); `test_output_longer_than_2000_characters_is_a_failure` (`kind == "fallback"`, `rejected_check == "oversize"`); `test_unparseable_output_is_a_failure` (`rejected_check == "unparseable"`). Config tests: default off, `true`/`1` on, bad timeout value falls back to 4.0.
- [ ] **Step 2: Run**: FAIL. **Step 3: Implement.** The prompt asks for JSON only: `{"evidence":[{"quote":"…","element_id":"…"}],"severity":"…"}`, evidence listed first; states that the severity is final and must be repeated unchanged, that quotes must be copied word for word from the patient's messages, and that only IDs from the offered list may be used. `asyncio.wait_for(complete(prompt), timeout)`. `BaseLLMClient.chat` has no output-token limit, so the 400-token bound is enforced by the timeout and by rejecting output over 2000 characters (no provider client is changed).
- [ ] **Step 4: Run**: PASS. **Step 5: Commit**: `feat: add the situation summary extract call and orchestration`.

### Task 5: Wire into the triage turn and the chat response

**Files:**
- Modify: `backend/services/llm_agent.py`, `backend/routers/chat.py`
- Test: `backend/tests/llm/test_summary_wiring.py`

**Interfaces:**
- Consumes: `build_summary`, `situation_summary_enabled`, `find_red_flags`, `_TurnContext`, `self._chat`.
- Produces: `_TurnContext.spent_before: int = 0` (set in `_turn_context` from the existing `spent`); the triage result dict gains `"summary": dict | None`; the chat response gains `summary`.

- [ ] **Step 1: Write the failing tests** (pattern: `test_emergency_wording.py`, fake `BaseLLMClient`): flag off: response equals the flag-on response minus `summary`, and the fake client records exactly the calls it made today (no extra); flag on, valid fake output: triage turn carries `summary.kind == "verified"`; `test_the_extract_call_never_changes_severity_or_reply` (flag on vs off over three vignettes: `severity`, `response`, `recommended_facility` identical); `test_a_capped_conversation_makes_no_extract_call`; `test_low_room_makes_no_extract_call` (`spent_before + tokens_used + 2000 > cap`); `test_floor_shadow_decided_below_floor_gives_the_fallback` (red-flag text, decided `moderate`); `test_provider_error_in_the_extract_call_leaves_the_reply_unchanged`; `test_a_followup_turn_has_no_summary`; `test_the_summary_tokens_are_counted_in_tokens_used`; the chat route test in `test_chat.py` style: JSON has `summary` key null when off.
- [ ] **Step 2: Run**: FAIL. **Step 3: Implement.** In `_run`'s triage branch, after the reply guard (`reply_problem` handling) and before the return: if the flag is on and not `ctx.capped` and there is room, call `build_summary` with `complete` a thin closure over `self._chat(ctx, messages=[LLMMessage(role="user", content=prompt)], tools=None, temperature=0)` returning `resp.content or ""`; `floor_active = bool(find_red_flags(user_texts))`; log `summary_shown` or `summary_rejected` (`check` field only) through the existing logger with closed ids; put `summary` (model dump) in the returned dict. In `chat.py` add `"summary": result.get("summary")` to the triage-turn response; followup turns return null.
- [ ] **Step 4: Run** `pytest tests/llm tests/test_chat.py -q`. Expected: PASS, and the existing suites unchanged.
- [ ] **Step 5: Commit**: `feat: attach a verified situation summary to the triage response behind a flag`.

### Task 6: API documentation

**Files:** Modify `docs/API.md`.

- [ ] **Step 1:** In the `POST /chat/message` section document `summary` (fields, `kind`, null cases), the settings `SITUATION_SUMMARY_ENABLED` and `SUMMARY_TIMEOUT_SECONDS` in the settings table, and the fallback and link rules in two short paragraphs. No secret names.
- [ ] **Step 2: Commit**: `docs: document the situation summary field and its settings`.

### Task 7: Webapp block

**Files:**
- Create: `webapp/src/components/triage/SituationSummary.tsx`, `SituationSummary.test.tsx`
- Modify: `webapp/src/Menucomponents/subcomponent/ChatPanel.tsx`

**Interfaces:**
- Consumes: `SituationSummary` from `shared/types.ts`.
- Produces: `SituationSummaryBlock({ summary }: { summary: SituationSummary }): JSX.Element` with the static heading "What we understood from what you shared".

- [ ] **Step 1: Write the failing vitest tests**: a verified summary renders, per pair, quote then source then claim in DOM order; a pair with `source_url` renders an anchor with `target="_blank" rel="noopener noreferrer"` and the url; a pair with null url renders the source text and no anchor; `source_note` renders under the source; a fallback renders only the closing line; the closing line is always the last element; no raw HTML is injected (a quote containing `<img onerror>` renders as text).
- [ ] **Step 2: Run** `npx vitest run src/components/triage/SituationSummary.test.tsx`: FAIL. **Step 3: Implement** the component (Tailwind, same card style as `TriageCard`, no new package). In `ChatPanel.tsx` keep `response.summary` in state keyed by the assistant message id (set where `response.triage` is handled) and render the block directly after `TriageCard` for the last assistant message when the key exists.
- [ ] **Step 4: Run** vitest and `npx tsc -b`: PASS. **Step 5: Commit**: `feat: show the situation summary block under the triage card`.

### Task 8 (cuttable, funnel events)

**Files:** Create `migrations/postgres/versions/20261124_0008_summary_events.py`; modify `backend/services/guest_store.py`, `backend/models.py`, `backend/routers/demo.py`, `backend/routers/chat.py`, `docs/API.md`, `webapp` (one `fetch` on link click).
**Interfaces:** event types `summary_shown` (server, `kind` stored in a new nullable `summary_kind` text column, values `verified|fallback`) and `summary_link_tapped` (client via `/events`, new nullable `element_id` text column, check pattern `^[0-9]{3}(\.[0-9]+)?$`). `summary_rejected` stays a structured log line, not a table row (a deviation from the spec: it keeps the migration to two types).

- [ ] **Step 1: Write the failing tests** in `test_guest_store.py` style: both events insert with the closed fields; both can repeat in a session (outside the unique index); a bad `element_id` is rejected by the model; `/events` accepts `summary_link_tapped` only with `element_id`; no message text is stored.
- [ ] **Step 2: Implement** the migration (pattern: `20261123_0007_slot_events.py`: new columns, widened `events_type_check`, the field-only-on-matching-type constraint, the narrowed partial unique index), `record_summary_event`, the `GuestEventRequest` type and fields, and the click `fetch`. The migration is not additive for the running API (the `on conflict` predicate changes): apply it together with the matching backend, as 0007 documents.
- [ ] **Step 3: Run** the backend and webapp suites: PASS. **Step 4: Commit**: `feat: record summary shown and link tapped events`.

### Task 9: Evaluation and release gates (no flag turns on before all pass)

**Files:** Create `backend/scripts/summary_eval.py` (CLI, resumable, prints one summary line); output under `artifacts/2026-11-24-summary-eval/` (not committed).

- [ ] **Step 1: Announce** the run to the user (provider calls on the Groq free tier, count of calls) and wait for the go-ahead.
- [ ] **Step 2: Implement and run, detached** (`nohup … &`, summary line only): the 27 vignettes with the flag on; per triage turn record verified, fallback, skipped (by reason), added latency, tokens; print verify rate, fallback rate, timeout rate, p50 and p95 latency, tokens per summary, and the share of conversations with no candidate. Export a random 20 verified pairs to a file for the human relevance spot check.
- [ ] **Step 3:** The nightly gate (7 sentinels) passes with the flag on; the invariance test from Task 5 passes.
- [ ] **Step 4: Manual gates, recorded in the task summary:** the user reviews the fixed strings (Task 3); `#page=N` is checked on one iPhone and one Android phone (if ignored, the visible "page N of the PDF" label is the fallback and this is noted); the link coverage printed by the Task 1 script is reported for the changelog.
- [ ] **Step 5:** Report the numbers. The flag stays off at deploy; citation precision and recall stay deferred (spec, Deferred).

---

## Self-Review

- **Spec coverage:** closed set and IDs, links script and rule, extract call (provider chain, JSON only, timeout, skip rules, cap room), five checks, outcomes table, contract and flag, events, evaluation, deferred items, clean-architecture split: each maps to Tasks 1 to 9. The spec's `max_tokens 400` is replaced by timeout plus an output-size rejection because the client interface has no such parameter (changing three provider clients is out of scope); `summary_rejected` is a log line, not a stored event (migration kept to two types).
- **Step scan:** signatures, test names and spec values are pinned; bodies are left to the implementer. The closed list of failed-check names (including `unparseable` and `oversize`) lives in Task 2 and is the only place names are defined.
- **Type consistency:** `VerifiedPair`, `CheckResult`, `SummaryOutcome`, `SituationSummary`, `Element`, `ElementPage` are named identically across tasks; `emergent_opener` is passed in by the caller everywhere.
- **Review Focus:** each line has its test in the named task.
- **Proportion:** about 1.2 times the spec's length; code appears only as signatures and test names.
