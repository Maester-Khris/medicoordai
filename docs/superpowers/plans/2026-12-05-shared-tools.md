# Shared tools (path B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** three typed read-only tools (search, details, travel times) in one in-process runtime, with `confirmed | estimated | unknown` travel-time labels, bounded route retries, coordinate-free traces, and a flag-gated single proximity path for `/facilities/nearby`.

**Architecture:** `services/shared_tools.py` holds a `ToolContext` (per-run caps, deadline, priority, retry budget, route provider) and a `ToolRuntime` with three methods. `routing.py` gains one new fetch function with retries; existing `routes_for`, `travel_minutes`, `remember`, `recall`, `ALL_TOOLS` and `POST /routes` are not changed. Nothing is exposed over HTTP in this plan.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, httpx, pytest (run from `backend/`), TypeScript types in `shared/types.ts`.

**Spec:** `docs/superpowers/specs/2026-12-05-shared-tools-design.md`

**Lenses used:** clean-architecture (tools are an inner service; HTTP and the route provider are plugins; `ensure_loaded` lives in `services/facilities.py`, not `proximity.py`, so `proximity` does not import the DB layer — a small deviation from spec section 8), pragmatic-programmer (one source for labels and caps, tracer slice first, reversibility via flags), clean-code (small named functions, no flag arguments), release-it (timeouts, retry budget, tokens per retry, deadline, flag off), TDD (test first, watch it fail).

## Global Constraints
- Run Python only in `source /home/niki/Documents/workenv/pydev/bin/activate`; run tests as `cd backend && doppler run -- pytest <path> -v`. No new Python dependency (`requirements.txt` untouched).
- Severity words only `routine | moderate | urgent | emergent`; travel modes `car | bike | bus | walk`; categories `hospital | ambulatory | residential` plus `all` on input.
- Types in `shared/types.ts` first, mirrored Pydantic models with `extra="forbid"`, type hints on every signature.
- Flags default off: `SHARED_TOOLS_ENABLED`, `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED`. With the first off, current behaviour and every existing test stay unchanged.
- Never read the H3 cache (`recall`) in the tools. No coordinates, H3 cells, distances or ETAs in traces or logs. Test locations are made up (e.g. 43.7000, -79.4000).
- `minutes` is `None` for `unknown`, never 0. `estimated` is never labelled `confirmed`.
- No changes to: `ALL_TOOLS`, `travel_minutes()`, `remember`, `recall`, `routes_for`, `POST /routes`, `GET /facilities` payload, path C files. No migration, no HTTP router, no MCP, no `open_now` filter.
- Commit steps below need the owner's explicit approval; one-line conventional message, no AI trailer. Do not push.

## Review Focus
- Empty or `None` facility cache when a tool runs → `ToolRuntime` must raise a clear error, not return an empty "success".
- Facility with `lat` or `lng` missing in the cache → travel time `unknown`, never 0, and search skips it.
- Duplicate or unknown `facility_ids` → validation error for duplicates; unknown ids reported in `not_found_ids` / per-id `unknown`, never a crash.
- A model-supplied field trying to raise priority (`severity` in the input) → rejected by `extra="forbid"`.
- Provider returns 429 twice, or the budget is exhausted → at most one retry, result `estimated` with a reason, no exception.
- Deadline already passed or call cap reached → structured error, no further provider call.
- `mode="bus"` with the transit flag off → no provider call, `estimated`, reason `mode_unverified`.

---

## Execution waves, file ownership and who builds what (decided 2026-12-05)

Lesson from paths B and C: parallel work must not depend on a sibling. Tasks 4 and 5 are split so that every task inside one wave touches different files and imports nothing a sibling in the same wave creates. A wave starts only when the previous wave is merged and its gate is green. Interfaces below are the fixed contract each task builds against.

| Wave | Task | Files it owns (no other task in the wave touches them) | Builder | Reviewed by |
|---|---|---|---|---|
| 1 | T1 contracts and flags | `models.py`, `shared/types.ts`, `config.py` | Nemotron Lightning (chunks: python, then types) | Nemotron Ultra, Claude reads the gate result |
| 1 | T2 route fetch with retries | `services/routing.py` | agy (Hydrogen High, Neon on retry) | Claude reads the diff |
| 1 | T3 privacy scrub | `observability.py` | Claude | whole-plan code review |
| 1 | T4a `ensure_loaded` | `services/facilities.py` | Claude | whole-plan code review |
| 2 | T4b runtime, search, details | `services/shared_tools.py` (new) | Nemotron Super VL | Nemotron Ultra and Claude reads the diff |
| 2 | T5a recorded routes | `services/recorded_routes.py`, `tests/fixtures/recorded_routes.json` (new) | Qwen | Claude reads the diff |
| 2 | T6 flag swap and docs | `main.py`, `docs/API.md`, `CHANGELOG.md` | Claude | whole-plan code review |
| 3 | T5b travel times and labels | `services/shared_tools.py` | agy (Neon High) | Claude reads the diff |
| 4 | Whole-branch | none | Claude runs the full suite, `tsc -b`, `graphify update .`; then one code review of the whole plan | |

Rules for every wave:
- **All tests are written by Claude only**, committed on the integration branch before any code task of that wave starts (tests red). A builder never edits tests.
- Work happens on the integration branch `tmp/b-integration`, cut from the sprint branch after the spec and plan commit. Each builder gets its own worktree and throwaway branch (`tmp/omni-*`, `tmp/agy-*`) cut from the integration branch; Claude merges reviewed branches back into `tmp/b-integration`. The sprint branch is touched only after the owner says so.
- Gate command per task is plain `pytest` on that task's own test file, run by the wrapper without Doppler (unit tests need no secrets). Anything that needs environment variables, the local stack, a database write or a live provider call is run by Claude only. This plan has no migration and no live Geoapify call.
- Two failed passes on a chunk and Claude does that chunk itself.
- Free models take a whole task (several files if needed); a long task is cut into chunks and each chunk is a separate call. Fallbacks: Lightning then gpt-oss-120b then codestral; Step-5 and Mistral Large only as time-limited fallbacks.

---

## File structure
- Modify `shared/types.ts` (append tool types), `backend/models.py` (tool models), `backend/config.py` (two flags), `backend/services/routing.py` (new fetch), `backend/observability.py` (scrub), `backend/services/facilities.py` (`ensure_loaded`), `backend/main.py` (flag branch), `docs/API.md`, `CHANGELOG.md` (tick Sprint 26 item 2).
- Create `backend/services/shared_tools.py`, `backend/services/recorded_routes.py`, `backend/tests/fixtures/recorded_routes.json`, and tests listed per task.

### Task 1: Contracts and flags
**Files:**
- Modify: `shared/types.ts`, `backend/models.py`, `backend/config.py`
- Test: `backend/tests/test_shared_tool_contracts.py`

**Interfaces:**
- Produces (`models.py`): `ToolLatLng(lat: float ge -90 le 90, lng: float ge -180 le 180)`; `VerificationStatus`, `TravelTimeStatus`, `TravelTimeSource`, `TravelTimeReason` literals exactly as spec section 3; `SearchFacilitiesInput`, `FacilitySearchHit`, `SearchFacilitiesOutput(facilities, total_matched, truncated)`, `FacilityDetailsInput`, `FacilityDetail`, `FacilityDetailsOutput(facilities, not_found_ids)`, `TravelTimesInput`, `TravelTimeResult`, `TravelTimesOutput(mode, results, degraded)`. All `ConfigDict(extra="forbid")`; id lists unique (validator).
- Produces (`config.py`): `shared_tools_enabled() -> bool`, `geoapify_transit_confirmed() -> bool` (same `("1","true")` parsing as `slot_buttons_enabled`).
- Produces (`shared/types.ts`): matching names for every model above.

- [ ] **Step 1: Write failing tests** in `test_shared_tool_contracts.py`: `test_search_input_defaults_and_bounds` (radius 0 and 51 rejected, limit 51 rejected, defaults 10/10/`all`); `test_inputs_forbid_extra_fields` (a `severity` key in `TravelTimesInput` and an `open_now` key in `SearchFacilitiesInput` raise `ValidationError`); `test_facility_ids_must_be_unique_and_bounded` (details 1..10, travel 1..5); `test_origin_bounds` (lat 91 rejected); `test_unknown_result_has_null_minutes` (a `TravelTimeResult(status="unknown", minutes=None, ...)` is valid, `status="unknown"` with `minutes=0` raises); `test_flags_default_off_and_parse` (monkeypatch env: unset → False, `"true"` → True, for both flags); `test_ts_python_literal_parity` (read `shared/types.ts`, regex out the string-literal members of `TravelTimeStatus`, `TravelTimeSource`, `TravelTimeReason`, `VerificationStatus`, compare as sets with `typing.get_args` of the Python literals).
- [ ] **Step 2: Run** `cd backend && doppler run -- pytest tests/test_shared_tool_contracts.py -v` — expect FAIL (names missing).
- [ ] **Step 3: Implement** the types in `shared/types.ts` first, then the models in `models.py` and the two flags in `config.py`, with a model validator on `TravelTimeResult` enforcing `status == "unknown"` ⇔ `minutes is None`.
- [ ] **Step 4: Run** the same command — expect all PASS; then `cd webapp && npx tsc -b` — expect no errors.
- [ ] **Step 5: Commit** `git add shared/types.ts backend/models.py backend/config.py backend/tests/test_shared_tool_contracts.py` — `feat: add shared tool contracts and flags`.

### Task 2: Route fetch with bounded retries
**Files:**
- Modify: `backend/services/routing.py`
- Test: `backend/tests/test_routing_retries.py`

**Interfaces:**
- Consumes: `RetryBudget` from `llm.retry` (import only), `geoapify_limiter.take(count, priority) -> bool`, existing `parse_route`, `routing_url`, `GEOAPIFY_MODES`, `ROUTE_TIMEOUT`.
- Produces: `@dataclass(frozen=True) RouteFetchOutcome(route: dict | None, status: int | None, error_type: str | None, attempts: int)`; `async def routes_with_meta(origin: dict[str, float], facilities: list[dict], mode: str, *, priority: bool, retry_budget: RetryBudget, transport: httpx.AsyncBaseTransport | None = None, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> list[RouteFetchOutcome]` (same order as `facilities`; raises `RoutingNotConfigured` when no key). `error_type` values: `RateLimited` (limiter refused), `NoRoute`, `Timeout`, `HTTPStatus`, `Transport`, or `None` on success.

- [ ] **Step 1: Write failing tests** with `httpx.MockTransport` (pattern of `tests/test_routing.py`): `test_success_first_attempt` (attempts 1, route parsed); `test_429_then_200_retries_once_and_succeeds` (attempts 2, sleep called once with a value ≤ 1.0); `test_429_twice_gives_up_after_one_retry` (attempts 2, `route None`, `status 429`); `test_5xx_and_connect_error_are_retried`; `test_400_timeout_and_no_route_are_not_retried` (attempts 1 each); `test_each_attempt_takes_a_limiter_token` (monkeypatch `geoapify_limiter.take` to count calls: 2 for a retried call); `test_non_priority_refused_by_limiter_makes_no_http_call` (error_type `RateLimited`, attempts 0); `test_retry_budget_exhausted_blocks_retry` (budget with percent 1, floor consumed → no second attempt); `test_failure_logs_never_contain_key_or_origin` (caplog). 
- [ ] **Step 2: Run** `doppler run -- pytest tests/test_routing_retries.py -v` — expect FAIL.
- [ ] **Step 3: Implement** `_fetch_route_with_meta` (one call, classify the failure; do not touch `_fetch_route`) and `routes_with_meta`. Retry only 429, status ≥ 500, `httpx.ConnectError`, `httpx.RemoteProtocolError`; at most one retry; wait `min(1.0, Retry-After if given and ≤ 1.0 else random.uniform(0, 0.5))`; retry requires `retry_budget.allow_retry()` and `take(1, priority)`; call `retry_budget.record_call()` once per first attempt. Reuse the existing failure logger (type and status only).
- [ ] **Step 4: Run** the new file and `tests/test_routing.py tests/test_routing_budget.py tests/test_routes_router.py` — expect all PASS (existing code untouched).
- [ ] **Step 5: Commit** `git add backend/services/routing.py backend/tests/test_routing_retries.py` — `feat: add route fetch with bounded retries`.

### Task 3: Coordinate privacy scrub
**Files:**
- Modify: `backend/observability.py`
- Test: `backend/tests/test_privacy_scrub.py`

**Interfaces:**
- Produces: `_scrub_coordinates(value)` now also replaces the value of dict keys `lat`, `lng`, `origin`, `user_lat`, `user_lng` with `"[removed]"` and removes JSON text `"lat": 43.7` / `"lng": -79.4` inside strings; `class CoordinateScrubFilter(logging.Filter)` with `filter(record) -> bool` (always True) that scrubs `record.msg`, string `record.args`, and any extra attribute named in the key set; attached to the root logger inside `init_logging()`.

- [ ] **Step 1: Write failing tests**: `test_dict_keys_are_redacted` (nested dict and list), `test_json_text_is_redacted` (a string containing `{"lat": 43.7, "lng": -79.4}`), `test_query_string_scrub_still_works`, `test_log_filter_scrubs_extra_and_message` (logger with the filter, `extra={"origin": {...}}`, message with JSON text; assert captured record has no digits of the origin), `test_non_coordinate_numbers_untouched` (e.g. `facility_id`, `minutes`).
- [ ] **Step 2: Run** — expect FAIL.
- [ ] **Step 3: Implement** by extending the existing regex and dict branch (keep the query-string rule) and adding the filter class; attach it in `init_logging()`.
- [ ] **Step 4: Run** the new file and `tests/test_observability*.py` if present (`pytest -k observability`) — expect PASS.
- [ ] **Step 5: Commit** `git add backend/observability.py backend/tests/test_privacy_scrub.py` — `feat: scrub coordinates from logs and events`.

### Task 4: Runtime, search, details, verification
**Files:**
- Create: `backend/services/shared_tools.py`
- Modify: `backend/services/facilities.py` (add `ensure_loaded`)
- Test: `backend/tests/test_shared_tools.py`

**Interfaces:**
- Consumes: Task 1 models; `get_cached_facilities`, `set_cached_facilities`, `get_all_facilities`, `current_wait().wait_map` (values are dicts with `wait_minutes`), `proximity.haversine_km`.
- Produces: `facilities.ensure_loaded() -> list[dict] | None` (the self-heal from `main.py:198-201`, returns the cached list or `None` if still empty); `class ToolCapExceeded(RuntimeError)`, `class ToolDeadlineExceeded(RuntimeError)`, `class FacilitiesUnavailable(RuntimeError)`; `@dataclass(frozen=True) ToolCallTrace(tool: str, origin_present: bool, facility_ids: tuple[str, ...], status_counts: dict[str, int], attempts: int, retries: int, duration_ms: int)`; `@dataclass ToolContext(max_tool_calls: int, max_route_calls: int, deadline_s: float, priority: bool = False, route_provider: RouteProvider | None = None, retry_budget: RetryBudget = <fresh RetryBudget(percent=config.retry_budget_percent())>, clock: Callable[[], float] = time.monotonic, traces: list[ToolCallTrace] = [])` where `RouteProvider = Callable[[dict, list[dict], str], Awaitable[list[RouteFetchOutcome]]]`; `class ToolRuntime(ctx: ToolContext)` with `search_facilities(inp: SearchFacilitiesInput) -> SearchFacilitiesOutput`, `get_facility_details(inp: FacilityDetailsInput) -> FacilityDetailsOutput`.
- Verification rule: `verified` iff phone present or `weekday_hours` non-empty, else `unverified` with reason `missing_contact_and_hours`.

- [ ] **Step 1: Write failing tests** (made-up cache of 4 facilities set through `set_cached_facilities`, restored after): `test_search_orders_by_distance_and_applies_radius_category_limit`; `test_search_skips_facilities_without_coordinates`; `test_search_hit_has_no_travel_time_field`; `test_search_includes_wait_minutes_from_snapshot` (monkeypatch `current_wait`); `test_details_reports_not_found_ids`; `test_open_now_is_always_null`; `test_verification_rule_phone_or_hours`; `test_empty_cache_raises_facilities_unavailable` (after `ensure_loaded` returns None); `test_call_cap_raises_after_max_tool_calls`; `test_deadline_raises_when_clock_passes` (injected clock); `test_contexts_are_isolated` (two contexts, counters independent); `test_trace_has_no_coordinates` (JSON dump of the trace contains no origin digits); `test_ensure_loaded_reloads_when_cache_empty` (monkeypatch `get_all_facilities`).
- [ ] **Step 2: Run** `doppler run -- pytest tests/test_shared_tools.py -v` — expect FAIL.
- [ ] **Step 3: Implement** `ensure_loaded` in `services/facilities.py` and the context/runtime in `services/shared_tools.py`; each tool call first runs one private `_begin(tool)` that checks the cap and the deadline and returns a start time, and ends by appending a trace. Search uses `proximity.find_facilities_within` data already in the cache shape or filters the cache directly with `haversine_km`; pick the direct filter (needs `lat`, `lng`, `category`, `weekday_hours`, `phone`, `address`).
- [ ] **Step 4: Run** the same command — expect PASS; then `pytest tests/test_facilities.py tests/test_proximity_within.py -v` — PASS.
- [ ] **Step 5: Commit** `git add backend/services/shared_tools.py backend/services/facilities.py backend/tests/test_shared_tools.py` — `feat: add shared tool runtime with search and details`.

### Task 5: Travel times, labels and recorded routes
**Files:**
- Modify: `backend/services/shared_tools.py`
- Create: `backend/services/recorded_routes.py`, `backend/tests/fixtures/recorded_routes.json`
- Test: `backend/tests/test_travel_time_labelling.py`

**Interfaces:**
- Consumes: Task 2 `routes_with_meta`, `RouteFetchOutcome`; Task 4 context and runtime; `travel_time.estimate_minutes`, `proximity.haversine_km` (never `recall`).
- Produces: `ToolRuntime.get_travel_times(inp: TravelTimesInput) -> TravelTimesOutput` (async); `class RecordedRouteProvider(path: Path)` with `async __call__(origin: dict, facilities: list[dict], mode: str) -> list[RouteFetchOutcome]` that replays routes keyed by `(facility_id, mode)` and returns `error_type="NoRoute"` for a missing key; fixture file maps `"<facility_id>|<mode>"` to `{eta_minutes, distance_km, geometry}`. Source mapping: live provider → `geoapify_live`, `RecordedRouteProvider` → `recorded`, straight-line → `haversine_fallback`, none → `unavailable`. Reason mapping: `RateLimited→rate_limited`, `Timeout→provider_timeout`, `NoRoute→no_route`, `RoutingNotConfigured→not_configured`, other failures → `provider_error`. `degraded = any result not confirmed`.

- [ ] **Step 1: Write failing tests** (provider injected as a fake or `RecordedRouteProvider` on a temp fixture): `test_live_route_is_confirmed_with_source_geoapify_live`; `test_recorded_route_is_confirmed_with_source_recorded`; `test_failure_falls_back_to_estimated_with_reason` (parametrize the five reason mappings); `test_fallback_off_gives_unknown_with_null_minutes`; `test_missing_coordinates_is_unknown_not_zero`; `test_bus_with_transit_flag_off_makes_no_provider_call_and_is_estimated_mode_unverified`; `test_bus_with_transit_flag_on_is_confirmed`; `test_recall_cache_is_never_read` (`travel_time.remember` a value for the exact origin and facility, assert it is not used and `recall` is not called — monkeypatch `recall` to raise); `test_estimated_minutes_is_at_least_one`; `test_route_call_cap_stops_provider_calls` (`ToolCapExceeded` once `max_route_calls` is used); `test_priority_comes_only_from_context` (the fake provider records the `priority` it was given via the context; the input has no severity field); `test_trace_for_travel_times_has_no_distances_or_minutes`.
- [ ] **Step 2: Run** `doppler run -- pytest tests/test_travel_time_labelling.py -v` — expect FAIL.
- [ ] **Step 3: Implement** `get_travel_times` (resolve ids from the cache, unknown id → result `unknown` with reason `missing_coords`; one provider call per mode for all facilities that need routing; default provider is `routing.routes_with_meta` bound to `ctx.priority` and `ctx.retry_budget`) and `RecordedRouteProvider`; write a small fixture with two made-up facility ids.
- [ ] **Step 4: Run** the new file and Task 4 and Task 2 files — expect PASS.
- [ ] **Step 5: Commit** `git add backend/services/shared_tools.py backend/services/recorded_routes.py backend/tests/fixtures/recorded_routes.json backend/tests/test_travel_time_labelling.py` — `feat: add labelled travel times and recorded routes`.

### Task 6: B2 flag swap, docs, full run
**Files:**
- Modify: `backend/main.py` (the `/facilities/nearby` handler, around lines 231-262), `docs/API.md`, `CHANGELOG.md`
- Test: `backend/tests/test_b2_nearby_flag.py`

**Interfaces:**
- Consumes: `config.shared_tools_enabled()`, `facilities.ensure_loaded()`, `find_facilities_within`.
- Produces: with the flag on, `POST` and `GET /facilities/nearby` use the cache path in both modes; with it off, the handler is byte-for-byte the current logic.

- [ ] **Step 1: Write failing tests** with the app's `TestClient` (pattern of `tests/test_facilities_routes.py`): `test_flag_off_non_demo_still_calls_supabase_rpc`; `test_flag_on_non_demo_uses_cache_and_never_calls_rpc`; `test_flag_on_empty_cache_self_heals` (monkeypatch `get_all_facilities`); `test_flag_on_still_503_when_nothing_loads`; `test_post_body_coordinates_only` (POST with body returns rows, URL has no `lat=`); `test_get_still_works_when_flag_on`.
- [ ] **Step 2: Run** `doppler run -- pytest tests/test_b2_nearby_flag.py -v` — expect FAIL.
- [ ] **Step 3: Implement** by changing the branch condition to `demo_mode() or config.shared_tools_enabled()` and calling `ensure_loaded()` before `find_facilities_within` inside it. Add the flags, tools, labels and display rule to `docs/API.md`; in `CHANGELOG.md` Sprint 26 item 2 add a built line (no secret variable values; flag names are fine).
- [ ] **Step 4: Run the whole suite** `cd backend && doppler run -- pytest -q` — expect all PASS with no new failures; report any pre-existing failure by name. Run `cd webapp && npx tsc -b` — no errors. Run `graphify update .`.
- [ ] **Step 5: Commit** `git add backend/main.py backend/tests/test_b2_nearby_flag.py docs/API.md CHANGELOG.md` — `feat: gate the single nearby path behind the shared tools flag`.

---
**Self-review (done):** every spec section maps to a task (contracts 1, retries 2, privacy 3, runtime and verification and isolation 4, labels and recorded set 5, B2 and docs 6; sections 11 and 12 are deferrals). Names checked across tasks (`ToolContext`, `ToolRuntime`, `RouteFetchOutcome`, `routes_with_meta`, `ensure_loaded`). Review Focus items each have a named test above. **Not planned on purpose:** HTTP `/tools/*`, MCP, `TravelTimeCache` extraction, migration, `open_now`, D5; the real transit flag stays off until D5.
