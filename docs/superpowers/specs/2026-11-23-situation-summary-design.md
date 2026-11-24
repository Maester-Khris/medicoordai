# Situation summary with sources (design)

Sprint 25 (Natural Language and Lookup), item 3 "Situation summary with sources (extract and cite)". Branch `feat/natural-language-and-lookup`. Status: **draft, awaiting approval**. Implementation is T3 (extract, checks, template) and T3b (UI block), in a later session.

## Intent
Under the triage result, show "what we understood from what you shared": the patient's own words, each tied to the CTAS element it matched, with a link to the page of the public CTAS manual where that element is written. This is citation-aware retrieval with proof: every line can be checked by the reader, which is what sets it apart from a general chat model that only asserts. Trust is the product here, so the design is built so the model cannot put anything in front of the user that code has not verified.

## What the code does today (read)
- `services/llm_agent.py` `_run`: the model's `triage_response` call gives a severity. Then the red-flag floor and the mismatch check (both still `shadow`), the facility lookup, a grounded reply, `ensure_911_first`, then `reply_problem` (the groundedness gate), which in `enforce` swaps a bad reply for `capped_reply(severity, facility)`, the fixed template. `_TurnContext.tokens_used` counts model spend against `LLM_CONVERSATION_TOKEN_CAP` (22,000) and `ctx.user_texts` holds every patient message.
- `services/red_flags.py` `find_red_flags(user_messages)` is the floor's pattern source; `services/triage_eval.py` `reply_problem` is the deterministic prose/grounding gate.
- The closed set exists as data: `backend/triage/resources/symptom_triage_data.json` (165 complaints, 591 indicators). It has **no stable ID and no URL**: a complaint has `nacrs_code`, `name`, `source`, `source_pages`; an indicator has only `indicator`, `ctas_level`, `app_severity`, `followup_question`. `artifacts/followup_question_bank_v3.json` is a superset with `source_citation` but the backend does not load it.
- `graph/static_provider.py` (`StaticLookupProvider`) matches the conversation to a complaint with no network call.
- `ChatMessageResponse` (`shared/types.ts`) has `triage` and `question`; guest events are written server-side with closed ids (`slot_asked`, `answer_tapped`).
- Slot work found that Groq returned no tool call where Anthropic did (see the slot-buttons provider gap). This call therefore uses no tools.

## Goals
- A summary block built only from verified fields, in the order **cite, then claim**: the patient's words and the source come first, the statement that follows is a fixed sentence about what is cited.
- The extract call cannot change severity, route, facility or reply.
- Any check that fails gives the fixed fallback line; the model's text never reaches the user.
- Behind its own flag, off at deploy, reversible with no migration.
- Measurable: verify rate, link coverage, cost, latency.

## Non-goals
- No diagnosis, no probability, no "you may have". The block says what was said and what CTAS lists, nothing about what the patient has.
- No SNOMED graph links (off). No new provider or model. No change to the classifier prompt, the floor or the mismatch check (both stay `shadow`).
- No second route, no new table, no Supabase work.
- Raising the share of linkable elements is a later effort (see Links).

## Anti-goals (a failure even if it works)
- A quote the patient did not write, or a link that lands on the wrong page of a medical document.
- A summary that sounds reassuring when severity is `urgent` or `emergent`, or mentions 211 before 911.
- Any model-written word on screen.

## Approaches
- **A. Inline on the triage turn (chosen).** One extra call right after the classification is final, same response carries `summary`. No new route; only an optional field. A timeout or failure costs nothing but the block.
- **B. Separate request after the reply.** Faster first paint, but needs a new route, a second send of the conversation, and a loading state. Revisit only if measured latency is bad.
- **C. Deterministic only (no model).** Quotes from the static matcher. Cheapest, but cannot choose quotes the way the changelog binds; kept as the fallback shape, not the feature.

## Design

### Cite then claim
The model's output schema puts evidence first and nothing after it can be a claim: `{"evidence":[{"quote","element_id"}], "severity"}`. The rendered block follows the same order for each verified pair:

```
What we understood from what you shared
  You said: “my chest feels tight when I walk”
  Source: CTAS Participant Manual v2.5b, p.18, “Shock” (open page)
  So we looked at the warning signs for: Chest pain (cardiac features)
  ...
  <fixed closing line for the decided severity>
```
The quote is a slice of the patient's own message. The source line is the element's data fields. The claim sentence is a fixed template filled with the complaint name from the data. No model string is rendered.

### The closed set of CTAS elements (open question 1)
- **Complaint ID:** `nacrs_code` (e.g. `003`). **Indicator ID:** `{nacrs_code}.{n}` where n is the 1-based position in that complaint's `red_flags` in `symptom_triage_data.json`. The set is 165 + 591 = 756 IDs.
- IDs are positional, so a snapshot test stores the sorted `(id, indicator, ctas_level)` list and its SHA-256 and fails if the data file changes them without a deliberate update. This is the single place that fixes the set.
- The closed set is checked in full (any ID in the data). The model is *offered* only the candidate elements of the complaint(s) the static matcher found for this conversation (usually one complaint, under about 15 indicators), and an ID that is valid but not offered is also rejected.

### Links (open question 1, tested 2026-11-23)
- The participant manual is public at `https://ctas-phctas.ca/wp-content/uploads/2018/05/participant_manual_v2.5b_november_2013_0.pdf`. Tested: https 200, PDF, 818,746 bytes, **byte-identical** to the local copy in `artifacts/ctas/` (same SHA-256).
- The cited page numbers in the data are **printed** page numbers; the PDF page is printed + 4. Raw `#page=N` is therefore wrong; and many citations are generic modifier pages, 16 complaints share `p.55`. So the page is **not** taken from the citation.
- A script (`backend/scripts/build_ctas_element_pages.py`, run by hand, output committed) finds, for each indicator, the PDF page whose text contains the indicator's own wording (a complaint is a grouping, not a criterion: its name sits on two shared list pages, so complaints get no page and show their citation text), and writes `backend/triage/resources/ctas_element_pages.json`: `{element_id: {doc, pdf_page}}` for verified elements only, plus the source PDF's SHA-256. Elements not found get no entry. A test fails if the recorded hash is not the hash the script reports, and the script prints coverage.
- **Measured by the script (2026-11-24):** 157 of 165 complaints cite the participant manual (the ceiling for linking); 308 of 591 indicators (52%) have a verified page. Complaints get no link. The 8 complaints from the COT 2012 document have no link. Most indicators land on the generic modifier tables (pages 21, 22, 27), where the criteria are defined.
- **Rule:** a verified element renders `Source: <citation>, “<indicator>” (open page)` with `…#page=<pdf_page>`. An element with no verified page renders the citation text and no link. A COT 2012 element renders the citation text plus "From the COT 2012 document, no online reference yet".
- **Known limits, recorded:** `#page=N` is honoured by desktop browsers but often ignored by phone PDF viewers (the user lands on page 1 of 79). Not testable in CI. **Gate:** a manual check on one iPhone and one Android phone before the flag is turned on; if it fails, the link opens the manual with the page number shown in the visible label ("p.22 of the PDF"). Coverage (52% of indicators at the start) goes in the changelog; raising it is the next effort.

### The extract call (open question 2)
- **Provider:** the existing chain and its pinned model (Groq free tier first). No new provider, no new model setting. Announce the run before any eval that uses it (budget is low).
- **Mode:** JSON only, no tools, parsed with a Pydantic model. Any parse failure is a failure.
- **Input:** the patient's messages only (not the assistant's), the decided severity (as context, labelled final), and the candidate element list (id, indicator, complaint name). Estimated 0.8 to 1.5k input tokens, `max_tokens` 400.
- **When:** only on the final triage turn, only if the flag is on, only if the conversation has room under the 22,000 cap for this call (otherwise `summary: null`). Its tokens count in `ctx.tokens_used`.
- **No candidates (my call):** if the static matcher finds no complaint for the conversation there is nothing to cite; the call is skipped and `summary` is `null`. This is expected for vague conversations and is counted in the real run.
- **Timeout and failure (my call):** `SUMMARY_TIMEOUT_SECONDS` default 4. A timeout, a provider error or an open breaker gives `summary: null` and the chat is unchanged. The call is bounded by the existing breaker; it never blocks the reply for longer than the timeout.
- **Cannot change severity:** the model returns a severity only so it can be compared. The severity shown comes from the classifier. Test: the full response with the flag on and off is identical except for `summary`.

### Deterministic checks (open question 3)
Applied to the parsed output, all pure functions in one module with no model import. Any failure discards the whole model output.
1. **Quote is in the conversation.** Normalise both sides (Unicode NFKC, case-fold, curly to straight quotes and dashes, collapse whitespace; letters and digits are never dropped). The quote must be a substring of **one** patient message. A quote spanning two messages fails. A quote from an assistant message fails. The rendered text is the original characters of the patient's message at the matched position, not the model's string.
2. **Quote size:** 3 to 25 words; at most 3 pairs; no duplicates; a quote that contains a markup tag (reuse the `reply_problem` pattern) or a URL fails.
3. **ID is in the closed set and in the offered candidates.**
4. **Severity** equals the classifier's severity and is not below the red-flag floor: `emergent` if `find_red_flags(user_texts)` is non-empty. Computed regardless of the floor's `shadow` mode, as a read-only check; the floor itself is untouched.
5. **Element has a link entry or not:** this does not fail the block; it only decides link or citation text.

**Known limit (recorded, not hidden):** a quote that is really in the text paired with a valid but irrelevant element passes every check. Candidate restriction narrows it; the real run measures it by human spot check (see Evaluation).

### What shows (open question 4)
- All checks pass and at least one pair: the cited block above, with a fixed closing line.
- The model returned no pairs (nothing to cite): no block.
- A check failed: the **fallback line only**, rendered from decided facts: "Based on what you shared, we assessed this as {severity}." No quotes, no sources.
- Flag off, timeout, error, no room: no block.
- Fixed wording lives in one module with a fingerprint test (like `test_emergency_wording`). For `emergent` the closing line is "Call 911 now" in the same form `ensure_911_first` uses; no line ever mentions 211 before 911; no line contains "may have", "likely", "diagnos". The strings are reviewed by the user before the flag turns on.

### Contract (open question 5; `shared/types.ts` first, then Pydantic)
```ts
export interface SummaryEvidence {
  quote:       string          // slice of the patient's own message
  source:      string          // citation text from the data
  source_url:  string | null   // verified manual page, else null
  source_note: string | null   // e.g. COT 2012 note
  claim:       string          // fixed template sentence
  element_id:  string          // closed-set id
}
export interface SituationSummary {
  kind:     'verified' | 'fallback'
  severity: Severity           // the classifier's value
  evidence: SummaryEvidence[]  // empty for 'fallback'
  closing:  string             // fixed line
}
// ChatMessageResponse gains:  summary: SituationSummary | null
```
- All text is rendered by the backend (one place for wording and tests); the webapp lays out the fields and makes the link. `docs/API.md` documents the field and the flag.
- Flag `SITUATION_SUMMARY_ENABLED` (same shape as `SLOT_BUTTONS_ENABLED`; off when unset) and `SUMMARY_TIMEOUT_SECONDS`.
- Events, closed ids, never message text: server-written `summary_shown` (`kind`, evidence count), `summary_rejected` (`check` name), and client-posted `summary_link_tapped` (`element_id`, a public CTAS id, no PII), which needs adding to the allowed `/events` types.

### Where it lives (clean architecture)
A pure module `services/situation_summary.py` holds the checks and the renderer; it imports no client. A function type `complete(prompt) -> str` is passed in by `llm_agent`, so the checks test without a model. `llm_agent._run` calls it once, after the reply guard, inside the triage branch only.

## Evaluation (open question 6)
- **Deterministic tests with forged model output:** quote not in text; quote only in an assistant turn; quote spanning two patient turns; quote too short, too long, markup, URL; more than 3 pairs; ID outside the closed set; ID valid but not offered; severity mismatch; severity below the floor; unparseable JSON; model output containing extra fields and a canary string, asserting the canary appears nowhere in the response; the happy path; the element-without-link and COT cases; the ID snapshot; the page-file hash.
- **Invariance:** full response equal with the flag on and off except `summary`, over the sentinel conversations.
- **Nightly gate:** the 7 sentinels must pass with the flag on before it can merge. The run is announced first.
- **Real run (small, announced, free tier):** verify rate (turns with a verified block over triage turns), fallback rate, timeout rate, p50/p95 added latency, tokens per summary, and a human spot check of 20 pairs for relevance. No hard target is set before the first measurement; the numbers go in the changelog.

## Deferred (for the changelog, which the user edits)
- **Citation precision and recall.** Whether a cited element is the right one for the quote (precision), and whether the cited elements cover what the patient said that CTAS lists (recall), need a labelled set of conversation-to-element pairs. This sprint measures only the verify rate and a 20-pair human spot check; the new eval adds the two metrics.
- **Link coverage.** 52% of indicators (308 of 591) have a verified page at the start; raising it is the next effort.

## Constraints
- Severity values only `routine | moderate | urgent | emergent`.
- Types in `shared/types.ts` before the route's code; Pydantic for bodies; type hints throughout; `docs/API.md` updated.
- No paid or provider calls without announcing first. No Supabase. No secret names in public text.

## Skills that informed this
clean-architecture (pure checks behind an injected call), clean-code (small named checks, one wording module), pragmatic-programmer (design by contract on the output; tracer slice first: one verified pair end to end), release-it (timeout, breaker, flag as release switch, fallback instead of failure).

## Left to the builder
Exact prompt wording; the quote-to-original offset mapping; the default `max_tokens` after measuring; where the webapp component sits in the chat panel and its layout; exact fixed strings (reviewed by the user); the script's page-matching rule for indicator wording that spans lines.
