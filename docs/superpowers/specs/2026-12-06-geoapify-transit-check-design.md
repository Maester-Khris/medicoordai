# D5: Geoapify transit check and the `confirmed` rule for bus times

Date: 2026-12-06. Sprint 26 task D5 (task map: "Geoapify transit and terms"). Builds on the shared-tools design (`2026-12-05-shared-tools-design.md`, section 4, travel-time labels). The check itself is done; this spec records what it found and defines the code change that follows. Execution was held until A6 had run; A6 ran and was read on 2026-12-07, so the build is unblocked (section 8).

## 1. Goal and non-goals
**Goal:** decide when a `bus` travel time may be labelled `confirmed`, and define the smallest code change that makes the label true. Today `bus` times are always `estimated` (reason `mode_unverified`) because `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` is off. The live check shows the flag cannot simply be turned on: the current `confirmed` rule would accept a walking route as a transit time.

**Non-goals:** a departure-time input (the API has none), schedule accuracy against real timetables, Route Matrix with transit, `approximated_transit` mode, a transit-agency feed of our own, any change to the car, bike or walk labels, HTTP `/tools/*` routes, the agent loop. Landscape and map UI work are untouched.

## 2. Terms of use (read 2026-12-06)
Read from Geoapify's public pages by an agent run, with quotes. The quotes that decide the points below were re-checked against the live pages by hand: storage, attribution, commercial use, worldwide transit claim, liability. The credit formulas and the response fields were not re-checked by hand. The full report is `artifacts/research/` if the owner wants it kept (not committed yet).

| Question | Finding | Effect on D5 |
|---|---|---|
| Store or cache routing results | Allowed, no time limit: "you can store and redistribute your results"; "store and reuse calculated routes" | Recorded-route fixtures (`recorded_routes.json`) are allowed |
| Attribution | "© OpenStreetMap contributors" always; "Powered by Geoapify" with a follow link is mandatory on the Free plan, "near the map or information provided by the service" | A travel time shown without a Geoapify map still needs it. **Open: check that the webapp shows it wherever routes or times appear (section 9)** |
| Public demo and commercial use on the Free plan | Allowed within the credit, rate and feature limits, with attribution | None |
| Health or medical use | No restriction stated. Service is "as is", no Free-plan SLA, no responsibility for decisions made from results | Reason to keep honest labels; no legal blocker |
| Limits | Free plan 3,000 credits a day, 5 requests a second | The check used about 10 credits |
| Cost of a transit request | Same Routing formula, about 1 credit per waypoint pair, no transit surcharge documented. The cost of `details=instruction_details` is not documented | **Open: measure (section 9)** |
| Transit coverage | "Worldwide", official GTFS feeds where available, approximated models elsewhere; Ontario not named; Geoapify warns approximated data has "many imperfections" and stop times "may be significantly off" | Tested by the live check (section 3) |
| Departure time | No departure or arrival time parameter | A transit time is a typical estimate, never a schedule |

## 3. Live check results (2026-12-06)
Ten Routing calls with the Geoapify free-plan key (eight `mode=transit`, a walk and a drive control), run by the throwaway script `backend/scripts/d5_transit_check.py` (branch `tmp/agy-d5-check`, commit `8ac96f8`, not merged). `details=instruction_details` was sent for transit so step types come back.

| Case | HTTP | Result | Min | Km | Step types seen |
|---|---|---|---|---|---|
| Union Station to Toronto General | 200 | real transit | 14 | 2.3 | `Transit`, `TransitConnectionStart`, `TransitConnectionDestination`, `PostTransitConnectionDestination` |
| Union Station to Sunnybrook | 200 | real transit | 48 | 12.2 | same set |
| Yonge and Eglinton to Sunnybrook | 200 | real transit with transfer | 27 | 3.6 | `Transit`, `TransitTransfer` |
| Markham to Scarborough General | 200 | real transit with transfer | 62 | 13.9 | `Transit`, `TransitTransfer` |
| Markham to Toronto General | 200 | real transit with transfers | 68 | 32.7 | `Transit`, `TransitConnection*`, `TransitTransfer` |
| Scarborough Town Centre to Scarborough General (0.4 km apart) | **200** | **walking only, no transit step** | 6 | 0.4 | `StartAt`, `Straight`, `Left`, `Right`, `DestinationReached` only |
| Orangeville to Toronto General | 400 | `No path could be found for input` | - | - | - |
| Algonquin area to Toronto General | 400 | `No path could be found for input` | - | - | - |
| Walk control | 200 | walking | 30 | 2.0 | - |
| Drive control | 200 | driving | 5 | 2.5 | - |

Findings:
1. **Ontario (Toronto and Markham) returns real transit routes**, including transfers.
2. **`mode=transit` can return HTTP 200 with a walking route and no error.** This is the key finding. A 200 with a valid time, distance and geometry is not evidence of transit.
3. **No transit at all returns an explicit 400**, with no silent fallback to walking or driving.
4. **Endpoints were not moved.** Largest shift of the returned route ends from the requested points: 14 m (Markham). The "moved several kilometres" warning in Geoapify's docs did not appear in this sample.
5. **Latency 0.3 to 2.2 s**, inside the 8 s route timeout.

Limits of the evidence: ten calls, one run, one day. Times were not compared with real TTC or GO timetables. Only the Greater Toronto Area and two far areas were tried.

## 4. The rule change
A `bus` result is `confirmed` only when all of these hold (the existing conditions from the shared-tools spec, plus the new third one):
1. a live provider response in this call for the exact origin and facility (or a recorded route inside a comparison run that says so), with a valid ETA, distance and at least 2 geometry points;
2. `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` is true;
3. **the route carries `transit_step is True`**, meaning the response contains at least one step whose type starts with `Transit`; a route with `transit_step` false or missing (for example an old recorded route) is never confirmed (case-sensitive; `Transit`, `TransitTransfer`, `TransitConnectionStart`, and so on).

| Provider answer for `bus` | Label | Source | Reason |
|---|---|---|---|
| 200, valid, has a `Transit*` step | `confirmed` | `geoapify_live` | `ok` |
| 200, valid, **no** `Transit*` step | `estimated` (straight-line estimate, never the walking time) | `haversine_fallback` | **`no_transit_step`** (new) |
| 400 `No path could be found` | `estimated` if the fallback is allowed, else `unknown` | `haversine_fallback` or `unavailable` | `no_route` (**new mapping**: today an HTTP 400 surfaces as `provider_error`) |
| 429, 5xx, transport error | as today (one bounded retry, then fallback) | as today | as today |

Why the walking time is never used: a walk time under a bus label reads as a bus trip. The estimate is a straight-line figure already labelled as an estimate.

**Display rule (all consumers), added to the shared-tools display rule:** a confirmed `bus` time reads "about N min (typical)", because the API has no departure time. "Typical" never appears for car, bike or walk. The word "live" is never used for transit.

## 5. Contract and code changes (tests first)
Order follows the repo rule: types in `shared/types.ts` before the backend route or tool changes.

1. **`shared/types.ts` and `models.py`:** add `no_transit_step` to `TravelTimeReason`. No new field on `TravelTimeResult` (the "typical" wording is a display rule keyed on mode and status).
2. **`routing.py`, request:** for `mode=transit` only, send `details=instruction_details` in both `_fetch_route` and `_attempt_route`. No other mode changes.
3. **`routing.py`, `parse_route`:** also read the step types from `properties.legs[].steps[]`, from `instruction.type` when present, else `type`. Add a new key `transit_step: bool` to the route dict **for the `bus` mode only**; the key is absent for every other mode (read as "not applicable"), so existing consumers, fixtures and exact-dict tests are unaffected. `parse_route` still returns the route for a walking-only 200; the decision is made by the caller, so the data stays available for logging.
4. **`shared_tools.py`, `_result_from_outcome`:** for `mode == "bus"`, a route whose `transit_step` is not `True` goes to `_fallback_result` with reason `no_transit_step`; an HTTP 400 outcome (`error_type == "HTTPStatus"`, `status == 400`) maps to reason `no_route`. The flag check in `get_travel_times` stays.
5. **Fixtures:** `recorded_routes.json` has no `bus` entries today; add one with `transit_step: true` and one without the key. The existing test `test_bus_with_transit_flag_on_is_confirmed` must be updated, because its fake route has no step data and is now correctly `estimated`. Test response bodies are hand-built to the real shape (section 3: GeoJSON, one leg, steps with `instruction.type`) for: a real transit route, a walking-only 200, a 400, a transit route with no `legs`.
6. **Tests first (fail before the code):** parse a transit body (`transit_step` true); parse a walking-only body (false); non-transit modes give `None`; shared tools label the walking-only case `estimated` with `no_transit_step`; the same input labels `confirmed` once a `Transit` step is present and the flag is on; with the flag off both stay `estimated` with `mode_unverified`; the request for `bus` carries `details=instruction_details` and the request for `walk` does not; a bus result is never `confirmed` with minutes taken from a walking route.

## 6. The existing `/routes` endpoint (decision needed)
`routers/routes.py` calls `routes_for` directly with the mode the client sends, **not** through the flag. If `bus` is enabled for the client (`modes_enabled`), a walking-only 200 is shown today as a bus time on the map, with a drawn road shape. This is the same defect on the live path, and it exists whether or not D5 ships.

Options:
- **A (recommended):** `routes_for` treats a transit route with `transit_step is False` as no route for that facility (nulls, same as a failed call), so the existing "estimated route" and the 502 handling apply. One shared check in `parse_route`'s caller, one more test. Behaviour change on the live path, so ship it with the flag off at first and decide the production posture with the owner.
- **B:** leave `/routes` alone and record it as a known gap. Cheaper, leaves a wrong label on screen.
- **C:** disable `bus` in `modes_enabled` for the demo until D5 ships. Zero code, loses the feature.

**Decided 2026-12-07: option A** (owner). Ships with `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` off; production posture is the owner's call.

## 7. Rollout and flag posture
- `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` stays **off** everywhere until the owner says otherwise.
- After the build: enable on the preview deploy only, run the live script again from the merged code path (10 calls), confirm the table matches section 3, then decide production. Production turn-on is the owner's word.
- Rollback: unset the flag. Bus times return to `estimated`, nothing else changes.
- The "typical" wording ships with the same change, so a `confirmed` bus time is never shown without it.

## 8. Sequencing (the A6 constraint)
The code change edits `routing.py`, `shared_tools.py`, `models.py` and `shared/types.ts`. A6 (the paired paid run) is guarded by a run manifest and a provider host pin. The shared tools are not registered with any model, so the change cannot alter an A6 conversation, but changing backend files mid-run still muddies what was measured. So the build waited for A6. **Update 2026-12-07:** A6 ran and was read, and the model-driven loop was merged into the sprint branch at `acaca94`. None of the files D5 touches changed in that merge, and the loop never calls routing or the shared tools, so the hold is lifted. Nothing in this spec needs a paid LLM run; the only external calls are the final ten Geoapify calls.

## 9. Open items and risks
- **Cost of `details=instruction_details`:** not documented. Measure credits before and after the first preview run.
- **Attribution:** confirm "Powered by Geoapify" (follow link) and the OpenStreetMap credit appear wherever routes or travel times are shown. A bus time shown in a card without the map still needs it. If it is missing, add it in the same change.
- **Sample size:** ten calls. The preview re-run (section 7) adds a few more, including a facility far from any stop, before production.
- **Time fidelity:** unverified against real timetables; this is why the display says "typical".
- **Provider drift:** step type names come from Geoapify's docs and the live output. A provider rename would turn every bus result into `no_transit_step`, which is the safe direction (estimates), and the preview re-run would show it.
- **Throwaway script:** `backend/scripts/d5_transit_check.py` is not part of the product. Either delete it after the preview re-run or keep it under `backend/scripts/` as a documented probe; owner's choice.
- **Health use:** the terms are silent. No clinical claim is made from a transit time.

## 10. Definition of done
Tests in section 5.6 pass; the full backend suite passes with no failures; `tsc -b` is clean; preview re-run table matches section 3; owner decision recorded on `/routes` (section 6) and on production posture; the CHANGELOG line for D5 added without naming any secret variable.
