# D5 transit `confirmed` rule Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** a `bus` travel time is labelled `confirmed` only when Geoapify returned a route with at least one `Transit*` step; a walking-only 200 becomes `estimated` with reason `no_transit_step`; an HTTP 400 becomes reason `no_route`; confirmed bus times read "about N min (typical)".

**Architecture:** `routing.py` asks Geoapify for step types on `bus` requests only and `parse_route` reports `transit_step`; `shared_tools.py` decides the label from it; `/routes` (live path) applies the same check; the webapp adds the word "typical". Nothing else moves.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, httpx, pytest (run from `backend/`), TypeScript types in `shared/types.ts`, Vitest.

**Spec:** `docs/superpowers/specs/2026-12-06-geoapify-transit-check-design.md`. Evidence: ten live calls, 2026-12-06 (spec section 3).

## START CONDITION (met 2026-12-07)
A6 has run and been read; the owner said go. Worktree `../medicoordai-d5`, branch `tmp/d5-transit`, cut from `feat/agentic-sufficiency-and-map-navigation` at `acaca94`. The loop merge changed none of the files this plan touches.

## Global Constraints
- Python only in `/home/niki/Documents/workenv/pydev/` (activate it, or call its `python` directly when a wrapper uses `/bin/sh`); tests from `backend/`: `doppler run -p medicoord -c dev_personal -- pytest <path> -q` (dummy env values if outside Doppler, see the task map gotchas). The full suite is green at `acaca94`: any failure is real.
- `tests/fixtures/recorded_routes.json` is for D5 only; D4 and D6 use their own fixture file.
- Travel modes `car | bike | bus | walk`; severity words `routine | moderate | urgent | emergent`.
- Types in `shared/types.ts` first; Pydantic models stay `extra="forbid"`; type hints on every signature; no new dependency.
- `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` stays **off** in every environment. Do not turn it on in this plan.
- Never log or print the Geoapify key, a request URL, or an exception message (the key is in the query string). Test coordinates are made up (43.7000, -79.4000).
- No changes to car, bike or walk labels, `ALL_TOOLS`, path C files, HTTP `/tools/*`, the agent loop.
- Commit steps need the owner's explicit approval; one-line conventional message, no AI trailer; never push.
- Tests first for every task: write them, see them fail for the right reason, then implement.

## Review Focus
- A walking-only 200 under `bus` must never become `confirmed`, and its walking minutes must never appear anywhere (not as `minutes`, not in a log).
- `transit_step` missing (an old recorded route or an injected provider route) must read as "not confirmed", never as true.
- `details=instruction_details` appears for `bus` requests only; no other mode's request changes by a byte.
- HTTP 400 mapping must not hide real bad requests: it changes the reason only, never the label (`estimated` or `unknown` as before).
- `/routes` response model unchanged: `transit_step` is not leaked into `RoutesResponse`.
- Flag off: `bus` stays `estimated` with `mode_unverified`, no provider call (existing test must stay green untouched).
- Secret hygiene in the new tests and logs: no key, no URL, no exception text.

## Waves, file ownership, builders
| Wave | Task | Files it owns | Builder | Reviewed by |
|---|---|---|---|---|
| 1 | 1 Types and reason | `shared/types.ts`, `backend/models.py`, `backend/tests/test_models_travel_reason.py` (new) | agy Neon, small edit | Claude |
| 2 | 2 Parse and request | `backend/services/routing.py`, `backend/tests/test_routing.py` | agy Neon (edit to existing file, tests by Claude first) | Opus medium |
| 3 | 3 Labels and 400 mapping | `backend/services/shared_tools.py`, `backend/tests/test_shared_tools.py`, `backend/tests/test_travel_time_labelling.py`, `backend/tests/fixtures/recorded_routes.json` | agy Neon | Opus medium |
| 3 | 4 `/routes` check (needs owner decision A) | `backend/services/routing.py` (`_fetch_route` only), `backend/tests/test_routing.py` | Claude (tiny) | Opus medium |
| 4 | 5 "typical" wording, 6 attribution check | webapp files only | agy Neon, UI look unchanged | Claude |
| 5 | 7 Preview re-run, 8 close-out | script, docs, changelog | Claude plus owner | owner |

Task 4 starts after Task 2 is merged (same file). Tasks 3 and 4 can run in parallel: different files after Task 2. Free OmniRoute models are not used for edits to existing files (measured 2026-12-05); new test files may be written by Claude.

## File structure
- `shared/types.ts`, `backend/models.py`: `TravelTimeReason` gains `no_transit_step`.
- `backend/services/routing.py`: `parse_route(payload, *, mode=None)`, `_fetch_route`, `_attempt_route`.
- `backend/services/shared_tools.py`: `_result_from_outcome`.
- `backend/tests/fixtures/recorded_routes.json`: two `bus` entries.
- `backend/scripts/d5_transit_check.py`: the live probe (in this branch's history only until the owner decides, see Task 8).
- Webapp: the component that renders a bus time (`TransitModeGrid.tsx`; confirm with a grep), its test, a footer or credit line if missing.
- `docs/API.md`, `CHANGELOG.md`.

---

### Task 1: Types and reason
**Files:** `shared/types.ts`, `backend/models.py`, new `backend/tests/test_models_travel_reason.py`.
- [ ] Write the test: `TravelTimeResult(facility_id="a", minutes=12, status="estimated", source="haversine_fallback", reason="no_transit_step", attempts=0)` validates; an unknown reason string still raises `ValidationError`; `reason="no_route"` still validates. It fails now.
- [ ] Add `"no_transit_step"` to the `TravelTimeReason` Literal in `models.py` (line 481) and the union in `shared/types.ts` (line 399), same position (after `mode_unverified`).
- [ ] Run the test, then `cd webapp && npx tsc -b` (not `--noEmit`: it gives false negatives in this repo).
- [ ] Commit (after approval): `feat: add the no_transit_step travel-time reason`.

### Task 2: Step types in the parser and the request
**Files:** `backend/services/routing.py`, `backend/tests/test_routing.py`.
Interfaces: `parse_route(payload: dict, *, mode: str | None = None) -> dict | None`. When `mode == "bus"` the returned dict gains `transit_step: bool`; for every other mode the dict is exactly as today (no key). Step types are read from `features[0].properties.legs[].steps[]`: `step["instruction"]["type"]` if present, else `step["type"]`; `transit_step` is true if any type is a string starting with `Transit` (case-sensitive). A body with no `legs` gives `transit_step=False`. The walking-only route is still returned (data stays available).
- [ ] Write the tests (all fail first): a transit body (steps `StartAt`, `Transit`, `TransitTransfer`, `DestinationReached`) with `mode="bus"` gives `transit_step` true; a walking-only body (`StartAt`, `Straight`, `Left`, `DestinationReached`) gives false and the same eta, distance and geometry as before; a body with no `legs` gives false; the same transit body with `mode="car"` or no mode gives a dict equal to today's three keys exactly; step types given as `step["type"]` (no `instruction`) are read; non-string types are ignored. Request tests with `httpx.MockTransport`: a `bus` call carries `details=instruction_details` in the query and `mode=transit`; a `walk` and a `car` call carry no `details`; this holds for both `_fetch_route` (`routes_for`) and `_attempt_route` (`routes_with_meta`).
- [ ] Implement `parse_route`, pass `mode` from `_fetch_route` and `_attempt_route`, add the `details` parameter for `bus` only. Do not change retries, timeouts or logging. Do not log step types or the URL.
- [ ] Run `tests/test_routing.py tests/test_routing_retries.py` (existing tests must pass unchanged).
- [ ] Commit (after approval): `feat: read Geoapify transit step types for bus routes`.

### Task 3: Labels and the 400 mapping
**Files:** `backend/services/shared_tools.py`, `backend/tests/test_shared_tools.py`, `backend/tests/test_travel_time_labelling.py`, `backend/tests/fixtures/recorded_routes.json`.
Rule: in `_result_from_outcome`, for `mode == "bus"` a route whose `transit_step` is not `True` goes to `_fallback_result(reason="no_transit_step")`; an outcome with `error_type == "HTTPStatus"` and `status == 400` maps to reason `no_route` (all modes). The flag check in `get_travel_times` is unchanged.
- [ ] Write the tests (fail first): bus, flag on, route `{eta_minutes: 14, ..., transit_step: True}` is `confirmed`, source as configured, reason `ok`; same route with `transit_step: False` is `estimated` with `no_transit_step` and `minutes` equal to the straight-line estimate, never 14; same with the key missing is `estimated` with `no_transit_step`; the fallback off gives `unknown`, `minutes` None; a 400 outcome gives `no_route` for bus and for car; a 429 or 500 outcome still gives `provider_error` or `rate_limited` as today; flag off still gives `mode_unverified` with no provider call; a recorded `bus` route with `transit_step` true replays as `confirmed` only inside a comparison run that says so (existing rule), and the one without the key is `estimated`.
- [ ] Update the existing `test_bus_with_transit_flag_on_is_confirmed` so its fake route carries `transit_step: True` (its old route has no step data and is now correctly `estimated`). Say so in the commit.
- [ ] Add the two `bus` entries to `recorded_routes.json` (one with `transit_step: true`, one without), made-up coordinates.
- [ ] Implement the rule; add the 400 mapping next to `_ERROR_REASON_MAP`.
- [ ] Run `tests/test_shared_tools.py tests/test_travel_time_labelling.py tests/test_routing_retries.py`, then the full backend suite.
- [ ] Commit (after approval): `feat: confirm bus times only when the route has a transit step`.

### Task 4: `/routes` applies the same check (spec section 6, option A)
**Owner chose option A on 2026-12-07.**
**Files:** `backend/services/routing.py` (`_fetch_route`), `backend/tests/test_routing.py`.
- [ ] Write the tests (fail first): `routes_for` with `mode="bus"` and a walking-only 200 returns the `NO_ROUTE` nulls for that facility (and the other facilities in the call are unaffected); a transit 200 returns the route; the returned dict has exactly the old keys (`eta_minutes`, `distance_km`, `geometry`, plus `facility_id`) because `transit_step` is dropped before returning; the metric outcome for the walking-only case is `no_route`; nothing logged contains coordinates or the key; `POST /routes` with `bus` and every facility walking-only returns 502 "No route found" (existing behaviour for no routes), with the flag off and on.
- [ ] Implement: after `parse_route`, for `bus`, a route with `transit_step is not True` is treated as `NoRoute` (log type `NoTransitStep`, no coordinates); pop `transit_step` from the dict otherwise.
- [ ] Run the routing and routes-router tests, then the full suite.
- [ ] Commit (after approval): `fix: treat a walking-only bus route as no route on the routes endpoint`.

### Task 5: "typical" wording (webapp)
**Files:** the component that renders a bus time (find it: `grep -rn "bus" webapp/src/components` and `TransitModeGrid.tsx`), its test, `docs/API.md` (display rule).
- [ ] Write the Vitest test (fails first): a bus time renders "about N min (typical)"; car, bike and walk times render exactly as before; no word "live" is added anywhere.
- [ ] Implement the text change only. The look follows the Sprint 26/27 mockups: do not change layout, spacing or colours.
- [ ] Run `npm run test` and `npx tsc -b` in `webapp/`.
- [ ] Commit (after approval): `feat: label bus travel times as typical`.

### Task 6: Attribution check
**Files:** read-only first.
- [ ] Find where routes or travel times are shown (`MapPanel.tsx`, `TriageCard.tsx`, `TransitModeGrid.tsx`) and check whether "Powered by Geoapify" with a link and the OpenStreetMap credit are visible next to them (the map tiles are CARTO: check their own attribution line separately, it is not Geoapify's).
- [ ] If missing: write a test that the credit line renders where routes are shown, add the smallest credit line, and run `npm run test`. If present: record the file and line in the close-out note. No new design.
- [ ] Commit only if a change was needed (after approval): `fix: show the Geoapify credit next to route times`.

### Task 7: Preview re-run and credit measurement (owner present)
- [ ] Deploy the branch to preview with `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` still off. Check `/routes` with `bus`: a normal downtown pair returns a route, the 0.4 km pair does not.
- [ ] Owner notes the Geoapify credit counter, then the probe script runs its ten calls (`doppler run -p medicoord -c eval -- python scripts/d5_transit_check.py --go --out <scratch path>`). Owner reads the counter again: the difference is the real cost of `details=instruction_details` (about 10 credits expected). Add three more far or odd pairs if the owner wants a larger sample.
- [ ] Compare the table with spec section 3. Any `confirmed`-looking result without a `Transit*` step is a stop.
- [ ] Enable the flag on preview only, rerun the shared-tools smoke (a `bus` time labelled `confirmed` for a transit pair, `estimated` for the walking-only pair). Production stays off until the owner says.

### Task 8: Close-out
- [ ] Full backend suite and `npx tsc -b`; no failures.
- [ ] `docs/API.md`: `no_transit_step`, the 400 mapping, the "typical" rule. `CHANGELOG.md`: one D5 line under Sprint 26, no secret variable names, the numbers from the live check.
- [ ] Task map: mark D5 done with the commit ids; D6 is unblocked.
- [ ] Owner decides on `backend/scripts/d5_transit_check.py`: delete it, or keep it under `backend/scripts/` with a header saying it is a probe.
- [ ] Owner's word for merging into the sprint branch; delete the throwaway branches and worktrees (`tmp/agy-d5-check`, `/tmp/agy-d5`).

## Self-review against the spec
- Section 4 rule: Tasks 2 and 3. Section 5 list: Tasks 1, 2, 3 and the fixtures. Section 6 option A: Task 4. Section 7 rollout: Task 7. Section 8 sequencing: the start condition. Section 9 open items: credit cost (Task 7), attribution (Task 6), sample size (Task 7), throwaway script (Task 8). Section 5.6 test list is covered line by line in Tasks 2 and 3.
- Correction carried from planning: a 400 reaches `_result_from_outcome` as `HTTPStatus` with status 400 and maps to `provider_error` today; Task 3 changes only the reason.
