# Shared tools (path B: B2, B3, B4) design

Date: 2026-12-05. Sprint 26 items 2 and the Sprint 27 prerequisites. Built from the Gemini spec, then changed by the Opus review (five changes, applied below). Path C (map navigation) stays untouched.

## 1. Goal and non-goals
**Goal:** three typed, read-only tools (`search_facilities`, `get_facility_details`, `get_travel_times`) in one in-process runtime that the Sprint 27 agent, both baselines and a later MCP server all call; every travel time labelled `confirmed`, `estimated` or `unknown`; bounded route retries; one working proximity path for `/facilities/nearby`. All behind `SHARED_TOOLS_ENABLED` (default off).

**Non-goals (v1, about 6 h):** HTTP `/tools/*` router, MCP server, `TravelTimeCache` or `GeoapifyTokenBucket` extraction, migration 0011 or any index, `open_now` filtering (output field is always null; the filter is Sprint 27 work), changes to `ALL_TOOLS`, `travel_minutes()`, `recall`, `remember`, `routes_for` or `POST /routes`, any Supabase work, any new Python dependency, any change to the `GET /facilities` payload or its ETag.

Path C: no change. Shared vocabulary only: category values `hospital | ambulatory | residential` (plus `all` on input, as in `MapCategoryFilter`), travel modes `car | bike | bus | walk`, severity `routine | moderate | urgent | emergent`. The plan step's `origin: "user" | "anchor"` is resolved to coordinates by the caller; the tools only accept coordinates.

## 2. Approach
One deep module, `backend/services/shared_tools.py`, with a `ToolContext` and a `ToolRuntime`. Callers hold a fresh context per run. Rejected: HTTP-only tools (adds a hop, breaks per-arm isolation); changing existing functions in place (breaks `recommendation.py`, `routes.py` and four test files, and exposes tools to triage).

## 3. Contracts (types first)
Types go in `shared/types.ts` first, then mirrored Pydantic models in `backend/models.py` with `extra="forbid"`.

- `SearchFacilitiesInput`: `origin: LatLng`, `category: MapCategoryFilter = "all"`, `radius_km: int 1..50 = 10`, `max_wait_minutes: int | None`, `sort: "distance"`, `limit: int 1..50 = 10`. No `severity`, no `open_now`.
- `FacilitySearchHit`: `facility_id`, `name`, `category`, `address`, `phone`, `distance_km`, `wait_minutes`, `verification_status`. No travel time (straight-line numbers never look like routed ones).
- `FacilityDetailsInput`: `facility_ids` 1..10, unique. `FacilityDetail`: the hit fields except `distance_km` (details take no origin), plus `lat`, `lng`, `weekday_hours`, `open_now: null`, `unverified_reason`. Output also `not_found_ids`.
- `TravelTimesInput`: `origin: LatLng`, `facility_ids` 1..5 unique, `mode`. **No severity field** (see section 5). `allow_estimate_fallback: bool = True`.
- `TravelTimeResult`: `facility_id`, `minutes: int | None`, `status`, `source` (`geoapify_live | recorded | haversine_fallback | unavailable`), `reason` (`ok | rate_limited | provider_error | provider_timeout | no_route | missing_coords | mode_unverified | not_configured | cap_exceeded | deadline_exceeded`), `attempts`.
- Verification rule (uses only fields already in the cache, so no payload change): `verified` iff the facility has a phone or non-empty `weekday_hours`; otherwise `unverified` with reason `missing_contact_and_hours`. Outside demo mode the cache has no enrichment fields, so the rule still works on what it has. The unverified label must be shown by every consumer.

Errors in code (no HTTP in v1): `ToolCapExceeded`, `ToolDeadlineExceeded`, validation errors from Pydantic. Status codes only when the HTTP adapter exists (Sprint 27): 422 validation, 404 `disabled` (flag off), 404 `not_found`, 429 busy, 503 cache empty.

## 4. Travel-time labels
Release blocker: an estimate is never shown as confirmed.
- `confirmed` only when all hold: a live provider response in this call for the exact origin and facility; a valid ETA, distance and at least 2 geometry points; if mode is `bus`, `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` is true (default false until D5); source `geoapify_live`. A replayed recorded route has source `recorded` and counts as `confirmed` only inside a comparison run that says so in its report.
- The H3 cache (`recall`) is never read by the tools.
- `estimated`: straight-line `estimate_minutes` (min 1) with source `haversine_fallback`, when the live call was skipped or failed and `allow_estimate_fallback` is true and coordinates exist.
- `unknown`: `minutes = None` when coordinates are missing, or the live call failed with the fallback off. Never 0.
- **Display rule (all consumers):** `estimated` is always shown as "about N min (estimate)", never as a route time, never with a drawn road shape.

## 5. Retries, limiter, priority
- New `fetch_route_with_meta` in `routing.py` (the existing `_fetch_route` swallows every failure, so this is a new function; `routes_for` and its tests are unchanged). Retry only 429, 5xx, `ConnectError`, `RemoteProtocolError`; at most 1 retry; jittered wait up to 1.0 s (honour `Retry-After` if at most 1.0 s); never retry other 4xx, timeouts (8 s kept) or no-route. Every attempt, including the retry, takes a token from the existing limiter (`take(1, priority)`) and checks the context's own `RetryBudget` (10%).
- `RetryBudget` is reused from `llm/retry.py` by import, not moved.
- **Priority comes from the server, never from a tool argument.** `ToolContext.priority` is set by the caller from the triage result it holds (urgent or emergent). A model cannot raise it.

## 6. Fair comparison and isolation
- Each arm (agent, fixed rules, one call plus script) builds a fresh `ToolContext` with the same `max_tool_calls`, `max_route_calls`, `deadline_s` (wall-clock limit for the whole run) and the same trace format.
- The comparison uses a **recorded route set**: a JSON fixture of routes for made-up origins and the real facility ids, injected as the context's route provider. Live-provider runs are reported separately, run one at a time, and never mixed into the comparison table.
- Per-arm state lives in the context only (`RetryBudget`, call counters, traces). The shared limiter and the H3 cache stay process-wide because live runs are serial and the tools never read the cache.

## 7. Privacy
- `ToolCallTrace` and run records hold: tool name, `origin_present`, facility ids, status counts, attempts, retries, duration. **No coordinates, no H3 cell, no distances or ETAs per facility** (several exact distances give back the origin by trilateration).
- Extend `observability._scrub_coordinates` to redact dict keys `lat`, `lng`, `origin`, `user_lat`, `user_lng` and JSON `"lat":` and `"lng":` text, and attach a log filter. Tests use made-up Toronto coordinates only.

## 8. B2 (one proximity path)
No migration: `lat` and `lng` already exist in the demo database, and the in-memory list is 308 rows. Add `proximity.ensure_facilities_loaded()` (the same self-heal as `main.py:198-201`). With the flag off, the current `/facilities/nearby` code runs unchanged and every existing test stays green. With the flag on, `POST` and the deprecated `GET` use the cache path in both modes. `GET` is removed only after logs show zero callers.

## 9. Tests first (files)
1. `test_shared_tool_contracts.py`: strict schemas, closed enums, TypeScript and Python parity, no severity input.
2. `test_travel_time_labelling.py`: confirmed only from live exact-origin; recorded flagged; cache never read; fallback gives estimated; missing coordinates give unknown with null.
3. `test_routing_retries.py`: retry set, no retry on 400 and timeouts, retry takes a limiter token, budget caps retries, no key or origin in logs.
4. `test_shared_tools.py`: search, details, verification rule, call cap, deadline, priority only from the context, isolated contexts.
5. `test_privacy_scrub.py`: dict, JSON text, logs and traces contain no coordinates or per-facility distances.
6. `test_b2_nearby_flag.py`: flag off leaves the Supabase and demo tests untouched; flag on uses the cache with self-heal.

## 10. Tasks and hours (total about 6 h, a floor)
| Task | Hours |
|---|---|
| T1 types, flags (`SHARED_TOOLS_ENABLED`, `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED`, retry settings) | 0.75 |
| T2 failing tests (section 9) | 1.25 |
| T3 `shared_tools.py`: context, search, details, verification | 1.0 |
| T4 `fetch_route_with_meta`, `get_travel_times`, labels, recorded provider and fixture | 2.0 |
| T5 privacy scrub and coordinate-free trace | 0.5 |
| T6 B2 flag swap | 0.5 |

The Opus review re-estimated the original larger tasks at 1.5 to 2 times the spec's hours, so treat 6 h as the floor. Cut first, in order: T6, the recorded fixture (then say live-only and unfair), `max_wait_minutes`. Never cut: strict labels, privacy scrub, fresh context per arm, priority from the server.

## 11. Left to Sprint 27
D5 (live transit call and terms check, then the transit flag), HTTP `/tools/*` with a `tools` rate bucket, `open_now` hours parser (and a timezone data check), the agent loop and baselines wiring, the MCP stub, an index or migration only if a query ever needs it.

## 12. Risks and open items
- Live Geoapify answers drift and share one quota: that is why the comparison uses recorded routes.
- `verified` is a weak signal (phone or hours present), not a data-quality claim; say so in the UI wording.
- The red-flag list and clinical safety are untouched by this work; the tools never classify severity.
