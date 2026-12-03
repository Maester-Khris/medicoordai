# Map plan payload: implementation plan

Spec: `docs/superpowers/specs/2026-12-03-map-plan-payload-design.md`. Branch: throwaway `tmp/agy-map-payload`, cut from `feat/agentic-sufficiency-and-map-navigation`, in its own git worktree. Executor for the pure parts: Gemini 4 Hydrogen (High) through `claude-agy-orch` (display name `Gemini 4 Hydrogen (High)`; the id silently falls back; test commands need `bash -c`, the wrapper runs `sh`). Claude writes the tests first, writes Task 2 itself (it sits next to the red-flag path), and reviews every diff.

## Global constraints
- Python only through `source /home/niki/Documents/workenv/pydev/bin/activate`; run from `backend/`; env through `doppler run --`; no new dependency; standard library only for text normalisation (`unicodedata`).
- Worker edits files only; the wrapper runs tests and commits. One-line conventional commits, no body, no AI or co-author line. Test commits start with `test:`. Never push or merge; owner decides.
- Do not touch: `parse_plan`, `_nearest_emergent_hospitals`, the red-flag branch, `routers/`, `rate_limit.py`, `models.py`, `webapp/`, any `shared/` file.
- No live or paid model call in Tasks 1 to 3. The live check is Task 4 and uses only the free Groq call already configured in `dev_personal`.
- Severity words never appear here; do not add any.

## File structure
- Modify `backend/services/map_plan.py`: add `select_candidates`, `GENERIC_WORDS`, `MAX_CANDIDATES`; change `plan_map_request` payload and logging; remove `build_facility_index` (its only user is replaced).
- Modify `backend/llm/tools.py`: one description sentence ("candidates" instead of "index").
- Modify `backend/tests/services/test_map_plan.py`: replace the index test, add the cases below.

### Task 1: `select_candidates` (pure) — Hydrogen High, Claude writes the tests first
**Files:** `backend/services/map_plan.py` (add the function and constants only), `backend/tests/services/test_map_plan.py`.
**Interface:** `select_candidates(query: str, facilities: Sequence[Facility | Mapping[str, Any]], limit: int = MAX_CANDIDATES) -> list[IndexEntry]`. Reuse the existing `IndexEntry` type and the id/name/category/address reading of `build_facility_index` (move that reading into a private helper; do not duplicate it).
**Tests first (names are the contract):**
- `test_select_candidates_empty_when_query_names_no_facility` ("hospitals within 3 km", "nearest pharmacy", "clear filters").
- `test_select_candidates_finds_typed_name` ("show mount sinai" returns the Mount Sinai entry; case, punctuation and accents ignored, e.g. "Hôpital" style names).
- `test_select_candidates_generic_words_alone_match_nothing` ("hospital", "health centre").
- `test_select_candidates_requires_half_of_distinctive_words` (one of three distinctive words does not match; two of three does).
- `test_select_candidates_orders_by_matched_words_then_name_then_id` and `test_select_candidates_caps_at_limit` (limit 8 default; pass 12 matching).
- `test_select_candidates_skips_entries_without_id_or_name_words`.
**Done when:** the new tests pass and the older map plan tests are untouched and still pass.

### Task 2: use candidates in `plan_map_request`, log the reason — Claude
**Files:** `backend/services/map_plan.py`, `backend/llm/tools.py`, `backend/tests/services/test_map_plan.py`.
**Behaviour:** `index = select_candidates(query, facilities)`; `known_ids` from it; payload key `candidates`; prompt rule 5 and the `emit_map_plan` description say candidates; the `except Exception` branch logs `reason` (class name, plus integer `status_code` if the exception has one) with outcome `unavailable`.
**Tests first:** `test_payload_carries_only_candidates` (fake llm records messages: no match gives `candidates == []`; a typed name gives that one id), `test_model_cannot_reference_a_non_candidate_id` (valid-shape plan with a real but non-candidate id gives `empty`), `test_unavailable_logs_reason_without_message_or_query` (extend the existing no-query-text test: the 413-style exception's message text must not appear in any log record).
**Done when:** these pass; existing red-flag, malformed-output and valid-plan tests pass unchanged (adjust only fixtures that built a full index).

### Task 3: payload budget contract — Hydrogen High
**Files:** `backend/tests/services/test_map_plan.py` only (plus a tiny fixture loader).
**Tests:** `test_payload_budget_no_match_on_full_seed` and `test_payload_budget_eight_long_names`: load the 308 facilities from `artifacts/demo-seed/facilities_clean.json` if the file exists (skip with a clear reason if absent), build the real message list through the fake llm, assert total characters under 4,000 and 8,000 (spec point 5). Print the measured sizes in the assertion message.
**Done when:** both pass or skip with the reason; if either fails, report the measured sizes, do not raise the limit.

### Task 4: verification — Claude, then agy browser recheck
1. Full backend suite in the worktree (`doppler run -- pytest -q` from `backend/`); report counts.
2. One live call with the free Groq provider through the real `plan_map_request` for "hospitals within 3 km" and "show mount sinai on the map"; record the latency and that no 413 occurs. Stop and report if either fails.
3. After the owner merges, restart the API (flags `MAP_NAV_MODE` and `CHAT_RESTORE_MODE` on) and relaunch the map UI check (agy, Hydrogen High) for steps 2 to 4 (plans, highlight, undo), step 6 (per-chat state: check captures 07 and 08 and find the chat-switch control) and the layout captures. Compare with `artifacts/map-nav-verification/NOTES.md` of 2026-12-03.

## Review focus
- No facility id can reach the validator except through the candidate list.
- The selector never returns more than 8 entries and never matches on generic words alone.
- No log record contains the query or an exception message.
- Nothing outside the file list changed.

## Stop conditions
A task blocked after two worker passes and Claude's own attempt; the worker asks for a dependency, secret or network call; a green test turns red and a few lines do not fix it; spec and plan disagree.

## Departures from the conversation (my calls, for the owner to check)
- Candidates carry the real ids, not short handles: eight ids cost about 200 tokens and a handle map would add a translation step and a bug surface.
- The code-written "which one?" and "not found" answers are left out: they need frontend work. With no candidates the plan has no facility action, and the existing `empty` outcome applies.
