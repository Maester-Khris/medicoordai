# Map Navigation and Per-Chat State (C1/C2/C3) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a visitor move and filter the map by typed text through one validated, undoable model call, route health requests safely in code, and keep one per-chat state so switching chats restores each result. All behind flags, default off.

**Architecture:** Pure TypeScript modules (validator, run, answer, alternatives) own every decision about what the map does. A thin FastAPI route `POST /map/plan` makes one forced tool call and runs the red-flag check first, in code. A frontend hook runs the call, validates, applies one reducer in one commit and keeps one undo snapshot. A per-chat store (in browser memory) holds triage and map state per `sessionId`.

**Tech Stack:** React 18, Vite, TypeScript strict, Tailwind, Vitest; Python 3.11 (pydev), FastAPI, pytest, Pydantic; `shared/types.ts`.

**Spec:** `docs/superpowers/specs/2026-12-02-map-navigation-and-chat-state-design.md`. Read it first; this plan decides only what the spec leaves open.

## Global Constraints
- Python: always `source /home/niki/Documents/workenv/pydev/bin/activate`. Never the system interpreter, a new venv, or `pip --user`. No new Python dependency and no new npm package; if one seems needed, stop and report.
- Env vars come through `doppler run --` unless already exported. Never a raw `.env`, never a secret value or key name in code, docs or commit messages.
- Severity values are exactly `routine | moderate | urgent | emergent`. UI labels use the shared map in `webapp/src/lib/severityLabels.ts` (the four words, no ESI numbers).
- TypeScript strict, no `any`, every props interface defined. Python: type hints on every signature, Pydantic for request and response bodies. New route types go in `shared/types.ts` first.
- Flags: `MAP_NAV_MODE = off | shadow | enforce` (default `off`, read with `guard_mode("MAP_NAV_MODE", "off")` from `backend/config.py`, exposed as `map_nav_mode` on `GET /config`) and `CHAT_RESTORE_MODE = off | enforce` (default `off`, exposed as `chat_restore_mode`). With both `off`, behaviour and markup are unchanged from today.
- `MAX_PLAN_STEPS = 5`, `MAX_RADIUS_KM = 50`, `emphasize` at most 10 ids, `search_facilities.limit` 1 to 10. Timeouts 6 s backend and 8 s client are guesses.
- No coordinates, addresses or typed query text in URLs, logs, Sentry or `localStorage`/`sessionStorage`. Log closed-enum outcomes only.
- The model never writes answer text, never calls DOM or component code, and never ranks by wait time.
- Commit style: one-line conventional commit, no body, no AI or co-author lines. One commit per task, all of the task's files in one `git add <f1> <f2> ...`. Never commit to `main` or `preview`. Work on a throwaway branch cut from `feat/agentic-sufficiency-and-map-navigation`.
- Tests: backend from `backend/` with `doppler run -- pytest <path> -q`; frontend from `webapp/` with `doppler run -- npm run test -- <path>`; type check with `npx tsc -b` (not `--noEmit`, a known false negative here). No live LLM or network in any test; a paid or live model call needs the owner's approval first.
- UI look follows the brainstorm mockups (see the spec's "UI base"); layout is the reference, not the copy.

## Review Focus
1. **Facility without an `id`** (`Facility.id` is optional in `shared/types.ts`): never in the model's index, never a valid focus target. Test in Task 1 and Task 3.
2. **`first_result` when the search is empty:** end state `no_match`, map unmoved, no error and no empty view. Test in Task 2.
3. **Radius or limit as string, float, 0, negative, 51:** rejected as `out_of_range`, whole plan, nothing applied. Test in Task 1.
4. **A late plan response after the user switched chats** (or sent a second request): dropped, never applied to the new chat, never overwrites the undo. Test in Task 5 and Task 8.
5. **Red-flag wording with no anchor, no GPS, or an unreachable backend:** 911 line still shown; hospitals come from the loaded list nearest downtown; chat offered. Test in Task 3 and Task 5.

## File Structure
- Modify `shared/types.ts`: `MapNavMode`, `ChatRestoreMode`, step and plan types, `MapRunEnd`, `MapAlternative`, `MapNavRequest/Response`, `AppConfig` fields; `docs/API.md`.
- Create `shared/mapNavCases.json`: validator cases used by both test suites.
- Create `webapp/src/lib/mapNavValidator.ts`, `mapNavRun.ts`, `mapNav.ts` (client call) and their `.test.ts`.
- Create `webapp/src/hooks/useMapNav.ts`, `useChatStateStore.ts` and tests.
- Create `webapp/src/components/map/components/MapNavBar.tsx` (input bar, mention chips, applied chips, Undo, alternatives, red-flag strip) and test.
- Modify `webapp/src/components/map/MapPanel.tsx`, `layers/MapFitBounds.tsx`, `components/FacilityMarkerLayer.tsx`, `icons.ts`, `webapp/src/Menucomponents/Home.tsx`, `webapp/src/App.tsx`, `webapp/src/components/mobile/MobileLayout.tsx`, `webapp/src/hooks/useTriageState.ts`, `webapp/src/lib/config.ts`.
- Create `backend/services/map_plan.py`, `backend/routers/map_plan.py`; modify `backend/main.py`, `backend/config.py`, `backend/llm/tools.py`, `backend/models.py`, `backend/services/rate_limit.py`; tests under `backend/tests/`.
- Modify `CHANGELOG.md` in Task 9 only.

## Review checkpoints (three)
After Task 3 (safety core: validator, run, health decisions), after Task 6 (map and input UI work together under the flag), after Task 8 (restore). Claude reads every diff from Neon High or OmniRoute; a free model is never the only reviewer.

---

### Task 1: Types, shared cases and the plan validator (Tier 1, Claude only)
Why Claude: a model-controlled path next to the 911 line; a wrong rule here fails no ordinary test.

**Files:**
- Modify: `shared/types.ts`, `docs/API.md`
- Create: `shared/mapNavCases.json`, `webapp/src/lib/mapNavValidator.ts`, `webapp/src/lib/mapNavValidator.test.ts`

**Interfaces:**
- Produces (types exactly as in the spec, Section 1): `MapNavMode`, `ChatRestoreMode = "off" | "enforce"`, `MapCategoryFilter`, `HoursFilterKey`, `MapCenterTarget`, `MapOrigin`, `ResultRef`, `MAX_RADIUS_KM`, `MapNavStep`, `MapNavPlan`, `MapNavRequest`, `MapNavOutcome`, `MapNavResponse`, `MapRunEnd`, `MapAlternative`; `AppConfig` gains `map_nav_mode: MapNavMode` and `chat_restore_mode: ChatRestoreMode`.
- Produces: `type ValidationFailureReason = "invalid_shape" | "empty_plan" | "too_many_steps" | "unknown_action" | "extra_fields" | "invalid_enum" | "out_of_range" | "missing_origin" | "unknown_facility_id" | "bad_reference" | "conflicting_steps"`.
- Produces: `validateMapPlan(plan: unknown, facilities: readonly Facility[], origins: { hasUserCoords: boolean; hasAnchor: boolean }): { ok: true; plan: MapNavPlan } | { ok: false; reason: ValidationFailureReason }`.
- Produces: `shared/mapNavCases.json` = array of `{ name: string, plan: unknown, origins: {hasUserCoords: boolean, hasAnchor: boolean}, facility_ids: string[], expect: "ok" | ValidationFailureReason, layers: ("client" | "server")[] }`, one or more case per spec rule #1 to #14, plus the Review Focus cases 1 and 3.

- [ ] **Step 1: Write the cases file and the failing test.** One test `it.each(cases)` runs `validateMapPlan` and asserts `expect`; plus named tests: `rejects_whole_plan_when_any_step_invalid` (valid step 1, bad step 3, result is `ok:false`), `rejects_radius_as_string_float_zero_negative_51`, `facility_without_id_is_not_a_valid_target`, `search_then_first_result_is_ok`, `first_result_without_search_is_bad_reference`, `emphasize_over_10_ids_rejected`, `unknown_key_lat_rejected_as_extra_fields`.
- [ ] **Step 2: Run to verify it fails.** `doppler run -- npm run test -- src/lib/mapNavValidator.test.ts` expect FAIL (module missing).
- [ ] **Step 3: Add the types to `shared/types.ts` first, then implement `validateMapPlan`** in the order of the spec table; one small function per rule, no React, Leaflet or network imports. Document the route and fields in `docs/API.md`.
- [ ] **Step 4: Run test and `npx tsc -b`.** Expect PASS and no type errors.
- [ ] **Step 5: Commit** `feat: add map plan types and validator`

### Task 2: Run, answer and alternatives (Tier 2, Neon High)
**Files:**
- Modify: `shared/types.ts` (add `MapViewState`, `MapViewSnapshot`, `ChatSessionState`, first)
- Create: `webapp/src/lib/mapNavRun.ts`, `webapp/src/lib/mapNavRun.test.ts`

**Interfaces:**
- Consumes: Task 1 types and `MapViewState` from the spec Section 5 (defined here in `shared/types.ts`: all fields listed in the spec, with `radius_km: number | null` and `highlightedIds: string[]`).
- Produces: `interface MapRunResult { end: MapRunEnd; results: Facility[]; alternatives: MapAlternative[] }`
- Produces: `runMapPlan(current: MapViewState, plan: MapNavPlan, facilities: readonly Facility[], origins: { user: LatLng | null; anchor: LatLng | null; downtown: LatLng }): { next: MapViewState; result: MapRunResult }`
- Produces: `renderMapAnswer(result: MapRunResult, plan: MapNavPlan): string` and `buildAlternatives(plan: MapNavPlan, facilities: readonly Facility[], origins): MapAlternative[]` (max 3, each plan passes `validateMapPlan`).

- [ ] **Step 1: Write failing tests** with these names and assertions: `folds_all_steps_into_one_state` (one returned state, input not mutated); `search_orders_by_distance_never_wait` (a farther clinic with the shortest wait stays after the nearer one); `radius_5_and_1_km_filter_by_distance`; `first_result_resolves_to_nearest_and_sets_selected_id`; `all_results_sets_highlighted_ids`; `empty_search_ends_no_match_and_returns_current_state_unchanged` (`next === current`); `no_match_alternatives_widen_10_25_50_then_hospitals`, each re-validated; `answer_says_unknown_for_missing_hours_and_wait`; `answer_never_ranks_by_wait`; `clear_filters_resets_category_hours_radius_highlight`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement the three pure functions.** Reuse `lib/distance.ts` for distance and the existing open-now/24h/weekend predicates `MapPanel.tsx` already uses (extract them if they are inline). `focus_facility` sets `selectedFacilityId` and a new `highlightRequest`; `emphasize` sets `highlightedIds`. Answer templates are fixed strings built from count, nearest name and distance, and the origin label.
- [ ] **Step 4: Run tests and `npx tsc -b`.** Expect PASS.
- [ ] **Step 5: Commit** `feat: add pure map plan run, answer and alternatives`

### Task 3: Backend planner core and health path (Tier 1 for the decision rows, Claude only)
**Files:**
- Create: `backend/services/map_plan.py`, `backend/tests/services/test_map_plan.py`
- Modify: `backend/llm/tools.py` (add `EMIT_MAP_PLAN`), `backend/models.py` (Pydantic models mirroring Task 1 types), `backend/config.py` (+ `backend/tests/test_config.py`: `map_nav_mode()`)

**Interfaces:**
- Consumes: `find_red_flags` (`services/red_flags.py`), `find_nearest_facilities` (verify signature in `services/proximity.py` before use), `BaseLLMClient.chat(..., force_tool=...)`, `cache.get_cached_facilities()`, shared cases from Task 1.
- Produces: `build_facility_index(facilities: Sequence[Facility]) -> list[IndexEntry]` (`id`, `name`, `category`, `address`; skips facilities without id).
- Produces: `parse_plan(raw: object, known_ids: frozenset[str]) -> MapNavPlan | None` (Pydantic discriminated union; rejects extra keys, unknown actions, out-of-range numbers, unknown ids).
- Produces: `async def plan_map_request(query: str, anchor: LatLng | None, facilities: Sequence[Facility], llm: BaseLLMClient) -> MapNavResponse` implementing the spec decision table: red flag matches first, on the raw query, before any model call, returns `outcome="red_flag"` with `nearby_hospitals`; model error, timeout or output that fails `parse_plan` returns `"unavailable"` or `"empty"`; a valid plan returns `"plan"`.

- [ ] **Step 1: Write failing tests** (fake `BaseLLMClient`): `red_flag_query_never_calls_model_and_returns_hospitals`; `red_flag_without_anchor_uses_loaded_hospitals_nearest_downtown`; `five_health_sentences_return_empty_or_red_flag` (fake model that follows the prompt rule returns an empty plan; "kid with fever" and "mom fell and hit her head" are listed in the test as known misses of the regex, expected to land on empty plan, not on a map move, with the fake model); `model_exception_returns_unavailable`; `malformed_tool_output_returns_empty`; `valid_plan_returns_plan`; `index_skips_facility_without_id`; `shared_cases_tagged_server_are_rejected` (loads `shared/mapNavCases.json`); `logs_contain_no_query_text` (capture logs during a red-flag and a plan call).
- [ ] **Step 2: Run** `doppler run -- pytest backend/tests/services/test_map_plan.py -q`, expect FAIL.
- [ ] **Step 3: Implement.** `EMIT_MAP_PLAN` is a `ToolDefinition` forced with `force_tool="emit_map_plan"`. The system prompt states: return ids, typed numbers and the listed enums only; return an empty `steps` array for any health or symptom request; never write answer text. Log only the outcome enum. Mode getter: `guard_mode("MAP_NAV_MODE", "off")`.
- [ ] **Step 4: Run tests.** Expect PASS.
- [ ] **Step 5: Commit** `feat: add map plan planner with code-owned health path`

**Review checkpoint 1** (Claude reads Tasks 1 to 3 diffs against the spec table and Review Focus 1, 2, 3, 5).

### Task 4: Route, flag, rate limit, config (Tier 2, Neon High)
**Files:**
- Create: `backend/routers/map_plan.py`, `backend/tests/routers/test_map_plan_router.py`
- Modify: `backend/main.py` (include router), `backend/services/rate_limit.py` (bucket `"map_plan"`), `backend/routers/` config endpoint and `webapp/src/lib/config.ts` (`DEFAULT_CONFIG` gets `map_nav_mode: "off"`, `chat_restore_mode: "off"`)

**Interfaces:**
- Consumes: `plan_map_request`, `MapNavRequest/MapNavResponse` models.
- Produces: `POST /map/plan` following `routers/geocode.py`: mode `off` returns 404 `{"code":"disabled"}`; rate-limited like the geocode bucket (`busy_response`); `shadow` runs the planner, logs the closed outcome and returns the response only to internal callers (header or env check chosen like the existing demo routes; mark the choice); `enforce` returns the response. Guest ids via `X-Guest-Id` as other routes.

- [ ] **Step 1: Failing tests:** `off_returns_404_disabled`; `rate_limited_returns_busy`; `shadow_does_not_expose_plan_to_guest_calls`; `enforce_returns_plan_for_valid_query`; `config_exposes_both_modes_default_off`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** the router, register it, add the bucket and config fields (config test in `test_config.py`).
- [ ] **Step 4: Run backend tests and `npx tsc -b`.** Expect PASS.
- [ ] **Step 5: Commit** `feat: add map plan route behind MAP_NAV_MODE`

### Task 5: Client call, hook, undo and concurrency (Tier 2, Neon High)
**Files:**
- Create: `webapp/src/lib/mapNav.ts`, `webapp/src/hooks/useMapNav.ts`, `webapp/src/hooks/useMapNav.test.tsx`

**Interfaces:**
- Consumes: Tasks 1 and 2; `useTriageState.ts:36` request pattern.
- Produces: `postMapPlan(req: MapNavRequest, signal: AbortSignal): Promise<MapNavResponse>` (throws a typed error for network, 429, 5xx, timeout at 8 s).
- Produces: `useMapNav(args: { facilities: readonly Facility[]; view: MapViewState; setView: (v: MapViewState) => void; origins: ...; sessionId: string; mode: MapNavMode }): { submit(query: string, anchor: LatLng | null): void; status: "idle" | "pending" | "applied" | "no_match" | "rejected" | "red_flag" | "empty" | "unavailable"; answer: string | null; alternatives: MapAlternative[]; hospitals: FacilityCandidate[]; undo(): void; canUndo: boolean; appliedChips: string[]; removeChip(i: number): void }`.

- [ ] **Step 1: Failing tests** (fetch mocked): `valid_plan_applies_once_and_snapshots_before_apply`; `undo_restores_whole_snapshot_in_one_step`; `second_request_aborts_first_and_drops_stale_response`; `rejected_or_aborted_request_keeps_previous_undo`; `manual_filter_edit_clears_undo`; `chat_switch_drops_pending_response` (Review Focus 4); `backend_down_5xx_429_timeout_each_give_unavailable_with_chat_offer`; `red_flag_shows_hospitals_and_does_not_apply_a_plan`; `shadow_mode_never_changes_view`; `tapped_alternative_revalidates_and_gets_its_own_undo`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `requestId` ref plus `AbortController`; validate with `validateMapPlan` before `runMapPlan`; on `end === "no_match"` do not call `setView`.
- [ ] **Step 4: Run tests and `npx tsc -b`.** Expect PASS.
- [ ] **Step 5: Commit** `feat: add useMapNav hook with undo and request cancellation`

### Task 6: Map state lifted, highlight, input bar (split: Nemotron builds the bar and ring, Claude does the controlled-state edit)
**Files:**
- Modify: `webapp/src/components/map/MapPanel.tsx`, `webapp/src/hooks/useProximitySearch.ts`, `webapp/src/components/map/config/proximity.ts`, `layers/MapFitBounds.tsx`, `components/FacilityMarkerLayer.tsx`, `webapp/src/Menucomponents/Home.tsx`, `webapp/src/components/mobile/MobileLayout.tsx`
- Create: `webapp/src/components/map/components/MapNavBar.tsx`, `MapNavBar.test.tsx`

**Interfaces:**
- Consumes: `useMapNav`, `MapViewState`.
- Produces: `MapPanel` accepts optional controlled `mapView?: MapViewState` and `onMapViewChange?: (v: MapViewState) => void`; without them it behaves as today (uncontrolled), so flag `off` is byte-identical in behaviour. It must stay wrapped in `memo` and not rebuild marker icons on unrelated keystrokes.
- Produces: `MapNavBar` props `{ nav: ReturnType<typeof useMapNav>; facilities: readonly Facility[]; onOpenChat: (prefill: string) => void }`: bottom terminal-style bar; `@facilities`, `@<facility name>` and `@location` mention chips (`@location` text goes to the existing `postGeocode`, code keeps the coordinates and sends only `anchor` in the request body); applied-plan chips with one Undo; the `no_match` alternatives as tap chips; the red-flag strip (911, hospitals, "Open symptom chat" with the text prefilled, never auto-sent). The 911 button stays visible in every state.

- [ ] **Step 1: Failing tests:** `panel_uncontrolled_behaves_as_before` (existing MapPanel tests unchanged and green); `controlled_view_drives_filters_and_distance_label_shows_custom_5_km`; `highlighted_ids_get_ring_and_focused_popup_is_bold`; `mapfitbounds_does_not_snap_to_cn_tower_after_a_plan`; `bar_renders_nothing_when_mode_off`; `location_chip_sends_anchor_in_body_never_in_url`; `undo_button_and_chips_render_after_apply`; `alternatives_chips_run_on_tap`; `red_flag_strip_shows_911_and_prefilled_chat_button`; `no_marker_rebuild_on_unrelated_input_change`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement in two parts.** Part A (Nemotron via `run.py`, test-gated): `MapNavBar.tsx` and the highlight ring in `FacilityMarkerLayer.tsx`. Part B (Claude writes it, Tier 1): the controlled-state edit of `MapPanel.tsx`, `useProximitySearch.ts` and `config/proximity.ts`. Radius rule: `PROXIMITY_OPTIONS` has only 10, 25, 50+ km, and `useProximitySearch` skips a radius that is not a preset. A custom radius (for example 5 km from `set_proximity`) must therefore query the largest preset that covers it and filter the result client-side by distance; add test `custom_radius_filters_client_side_and_does_not_skip_the_query`. `useProximitySearch` is the POST version since `bc05afb`; keep the body shape. Lift filters into `MapViewState` only when controlled; map `highlightedIds` to a stronger marker ring; style from the mockups (dark bar, teal chips, red bypass strip).
- [ ] **Step 4: Run the whole webapp suite and `npx tsc -b`.** Expect PASS, no existing test changed.
- [ ] **Step 5: Commit** `feat: add map navigation bar and controlled map state`

**Review checkpoint 2** (Claude reads Tasks 4 to 6 diffs; run the app locally in `shadow` then `enforce` to see the four mockup moments: filter, empty-result chips, red-flag strip, Undo).

### Task 7: Marker names, M-015 (Tier 4, OmniRoute, test-gated)
**Files:**
- Modify: `webapp/src/components/map/components/FacilityMarkerLayer.tsx`, `webapp/src/components/map/components/icons.ts` (or the file `icons.ts` lives in; verify path), `FacilityMarkerLayer.test.tsx`

- [ ] **Step 1: Failing test** `markers_have_accessible_names`: each single-facility marker has `title` and `aria-label` equal to the facility name; a grouped marker says `"N places at this location"`.
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement** `alt`/`title` on markers and `aria-label` on `L.divIcon`.
- [ ] **Step 4: Run tests.** Expect PASS. A failure twice moves this task up one tier.
- [ ] **Step 5: Commit** `fix: name facility markers for assistive tech`

### Task 8: Per-chat state and chat-restore (Tier 2, Neon High)
**Files:**
- Create: `webapp/src/hooks/useChatStateStore.ts`, `useChatStateStore.test.tsx`
- Modify: `webapp/src/App.tsx`, `webapp/src/Menucomponents/Home.tsx` (replace `onSwitchConversation={triageReset}`), `webapp/src/components/mobile/MobileLayout.tsx`, `webapp/src/hooks/useTriageState.ts` (+ `useTriageStateSession.test.tsx`)

**Interfaces:**
- Produces: `interface ChatSessionState { triage: TriageUIState; mapView: MapViewState; undoSnapshot: MapViewSnapshot | null; summaries: Record<string, SituationSummary>; pendingQuestion: { question: AnswerQuestion; messageId: string; label: string } | null }`
- Produces: `useChatStateStore(mode: ChatRestoreMode): { activeId: string; state: ChatSessionState; update(patch: Partial<ChatSessionState>): void; switchSession(nextId: string): void; promoteDraft(newId: string): void }`. With `mode === "off"`, `switchSession` resets as today (triage lost). With `"enforce"` it saves the live Leaflet `center`/`zoom` into the leaving slot and binds the next slot (or defaults).

- [ ] **Step 1: Failing tests:** `off_mode_switch_resets_like_today`; `enforce_restores_triage_selection_filters_undo_per_chat`; `route_response_for_chat_a_after_switch_updates_chat_a_only`; `draft_promotes_to_new_session_id`; `reload_clears_store_while_messages_reload`; `nothing_written_to_url_or_storage` (spies on `history`, `localStorage`, `sessionStorage`).
- [ ] **Step 2: Run, expect FAIL.**
- [ ] **Step 3: Implement.** Key the route cache and request ref in `useTriageState` by `sessionId`; the store lives in memory only.
- [ ] **Step 4: Run the whole webapp suite and `npx tsc -b`.** Expect PASS.
- [ ] **Step 5: Commit** `feat: add per-chat state store with chat-restore flag`

**Review checkpoint 3** (Claude reads Task 7 and 8 diffs; switch two chats by hand with `CHAT_RESTORE_MODE=enforce`).

### Task 9: Close-out (Tier 2, Neon High; Claude reviews)
**Files:**
- Modify: `CHANGELOG.md` (Sprint 26 item 3 line, no flag secrets, flag names are allowed), `docs/API.md`, `docs/ARCHITECTURE.md` (map navigation and per-chat state, one short paragraph each)

- [ ] **Step 1:** Run both full suites and `npx tsc -b`; record the test counts.
- [ ] **Step 2:** Update the three docs; state plainly that no clinician has reviewed the red-flag list and that the health path is tested, not clinically validated.
- [ ] **Step 3: Commit** `docs: record map navigation and chat-restore`

## Open items (settle before the named task starts)
- **Search tool vs B3/B4 (before Task 2):** the spec says one search/details definition shared with the Sprint 27 loop. B3 owns the typed shared-tools contract. Align the field names of `search_facilities` with B3 before Task 2, or mark the client step as the plan-step view of the same tool.
- **Token cost of the address column (Task 3):** measure the planner call with and without `address`; drop it if the cost is not worth it.
- **Shadow access (Task 4):** how internal callers are told apart from guests in `shadow`; pick the existing demo-route mechanism.
- **`find_nearest_facilities` signature and the existing open-now predicates (Tasks 2 and 3):** verified by the builder before use; not read for this plan.
- **Paid or live runs:** none in this plan. Tuning the planner prompt against a live model needs the owner's approval first.
