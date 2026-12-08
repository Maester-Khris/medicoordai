# D6 Two simple shortlist methods: design

Date: 2026-12-07 · Sprint 26 item 4 (comparison groundwork) · Status: draft for owner review

## 1. Intent
The Sprint 27 shortlist loop (the model sees each result and adapts) must beat simpler methods to be worth its cost. D6 builds the two simpler methods it is compared against:
- **(a) Fixed rules:** no model at all.
- **(b) One model call plus a fixed script:** the model reads the request once and returns a small plan; code runs the plan.

Both run on the D4 cases (`backend/tests/cases/shortlist/`, spec `2026-12-07-shortlist-cases-design.md`). In Sprint 26 D6 delivers the two methods with offline tests only. The grader and the first scored run are deferred to the Sprint 27 harness (CHANGELOG, Sprint 26 "Not in this sprint"), so every method is graded the same way.

## 2. Goals, non-goals, anti-goals
Goals:
- Two methods with one shared result shape that the Sprint 27 grader can check against the D4 rule types.
- Both methods get travel times through a narrow tool interface. In tests a world-backed version fills it, so D4's expected answers stay exact.
- Offline tests: no network, no paid call, no live model.

Non-goals:
- No grader and no scored run (Sprint 27).
- No production wrapper over `ToolRuntime` yet (my call, see section 6).
- No agent loop, no HTTP route, no UI, no MCP.
- No change to `backend/services/shared_tools.py` or `backend/tests/fixtures/recorded_routes.json`.

Anti-goals (a failure even if the tests pass):
- A method that invents minutes, shows an `estimated` or `unknown` time as confirmed, or gives a home without minutes a time.
- A method tuned on held-out cases (D4 section 6). Tests use only `held_out: false` cases.
- Methods that are not comparable: different tool access, a different result shape, or a different near-miss rule from the loop.

## 3. Approaches (owner picked 1, 2026-12-07)
1. **A small tool interface with two implementations (picked).** Methods depend on a narrow interface that returns the existing shared-tools types. A world-backed version is used in tests; a `ToolRuntime` wrapper fills it later. This keeps D4's answers exact and `shared_tools.py` untouched.
2. Methods call `ToolRuntime` directly, with tests patching the facility cache and plugging in a world route provider. Rejected: the tools compute their own `estimated` minutes from distance, so cases with estimated times (home-m, home-h) would get answers different from D4, and the methods would depend on a global cache.
3. Methods read the world file directly, with no tools. Rejected: the methods would not use the same tools as the Sprint 27 loop, which defeats the comparison.

## 4. Design

### 4.1 Tool interface (the port)
A `ShortlistTools` protocol with two operations:
- `list_homes(facility_type) -> list[Home]`: the homes of one type (`long_term_care` or `retirement`), each with `id` and `name`. No cost, waitlist, rating or language values.
- `async travel_times(origin_id, home_ids, mode) -> TravelTimesOutput`: the existing `models.TravelTimesOutput` and `TravelTimeResult` (status `confirmed`, `estimated` or `unknown`; reasons as in `models.TravelTimeReason`).

The interface works in start ids, not coordinates, to match the D4 world (my call; the future `ToolRuntime` wrapper maps an id to coordinates).

### 4.2 World-backed tools (test support)
`WorldShortlistTools(world, faults)` reads `backend/tests/fixtures/shortlist_world.json` and one case's `faults`:
- Returns the recorded status and minutes as they are (an `estimated` row stays `estimated` with its minutes; `unknown` has no minutes).
- Faults are per (home, traveller): `recovers_on_retry: true` fails on the first lookup of that pair (reason `provider_timeout` for `timeout`, `no_route` for `no_route`, status `unknown`) and answers on the next one; `false` fails every time.
- Counts calls per (home, traveller) so tests can check retries.
- Lives under `backend/tests/` (test support, not production code).

### 4.3 Shared domain rules (one place)
One module holds the rules both methods and the D4 validator use (D4 spec section 7a), so they cannot drift:
- `fits(times, limits)`: every traveller has a known time (`confirmed` or `estimated`) within their limit (`<=`).
- `NEAR_MISS_MAX_OVER_MINUTES = 10` and `is_near_miss(times, limits)`.
- The D4 validator imports the constant from here instead of defining its own (a small edit to `backend/tests/test_shortlist_cases.py`).

### 4.4 Result shape
One frozen result per run, the same for both methods (and later the loop):
- `shortlist`: home ids that fit.
- `near_misses`: home ids with each traveller's minutes and status.
- `unverified`: home ids whose time stayed `unknown` after the retry, never given minutes.
- `final_limits`: minutes per traveller after any loosening.
- `unknown_fields`: requested fields reported as Unknown (`language`, `cost`, `waitlist`, `hours`).
- `questions_asked`: list of question topics (always empty for D6; recorded for the grader).
- `trace`: tool calls, retries, model calls and tokens (reported, not graded).

### 4.5 Method (a): fixed rules
Input: the case's structured fields only: `travellers`, `limits_minutes`, `facility_type`. It does not read the request text (a plain filter form is the baseline).
1. List homes of the type; get travel times per traveller in batches of at most 5 (the `TravelTimesInput` limit).
2. Retry once any home whose result is `unknown` with a retryable reason (`provider_timeout`, `provider_error`, `rate_limited`); `no_route` is not retried.
3. Shortlist = homes that fit; near misses per 4.3; unverified = homes still `unknown` after the retry.
4. Never loosens, never asks, reports no unknown fields.

Expected by design: it fails the flexible, unclear-priority and unknown-field classes. That is the point of a baseline.

### 4.6 Method (b): one model call plus a fixed script
Input: the request text plus the same structured fields.
1. **One model call**, a forced tool call through the existing `BaseLLMClient` (the pattern of `services/map_plan.py`). The model returns a plan:
   - `stretch`: none, or `{traveller, max_minutes}`, only when the request states a number;
   - `unknown_fields`: the requested fields that are not in the data.

   Code validates the plan: the traveller must exist, `max_minutes` must exceed that traveller's limit, and the fields must be among the four. An invalid plan counts as "no stretch, no fields", and the trace records the rejection.
2. Run 4.5 steps 1 to 3 with the stated limits.
3. Only if the shortlist has fewer than 3 homes and the plan has a stretch, rerun the filter with that one limit set to `max_minutes`; the cut is fixed at 3 (my call, a named constant).
4. Never asks (one call means no second call to read an answer). It is expected to fail the unclear-priority class.

The model name comes from the environment, as on every service. Tests use a scripted fake client and make no network call.

### 4.7 Where things go (builder may adjust names)
- `backend/services/shortlist/` holds the protocol, result, domain rules and the two methods.
- `backend/tests/shortlist_world_tools.py` holds the world-backed tools.
- `backend/tests/test_shortlist_methods.py` holds the tests.

## 5. Tests (offline, test first)
- World tools: the recorded statuses and minutes are passed through; a recoverable fault fails once then answers; a permanent fault keeps failing; calls are counted.
- Domain rules: fit boundaries (`<=`), estimated counts, unknown never fits, near-miss cutoff at exactly +10 and +11.
- Method (a): on the non-held-out cases of classes 2, 4, 5 and 6 the result matches the D4 rules for shortlist, near misses, unverified and unchanged limits (checked with a small helper in the test, not a general grader). Also: it never loosens or asks, and it retries once.
- Method (b) with a scripted model: a stated stretch loosens only that traveller, to that maximum; an invalid plan falls back safely; unknown fields are reported; exactly one model call per run.
- Held-out cases are never loaded by these tests.

## 6. Calls made (owner to check)
- **No `ToolRuntime` wrapper in D6.** The real data has no long-term care or retirement subtype (place-type subtypes are Sprint 27, G2), so a correct wrapper cannot be written yet. It goes with the Sprint 27 harness.
- The interface uses start ids, not coordinates.
- Method (a) reads structured fields only; method (b) also reads the text.
- Retry once, only for retryable reasons; `no_route` is final.
- Method (b) loosens only below 3 homes.
- Neither method asks.

## 7. Process
- Spec, then a plan (`docs/superpowers/plans/2026-12-07-d6-simple-methods-plan.md`) of small test-first tasks with exact paths; spec and plan in one commit on the owner's word.
- New files only, so a free model or agy can build them under tests Claude writes; edits to existing files (the validator import) stay with Claude.
- Cut order: D6 is first to cut if the sprint runs short.

## 8. Skills that informed this
- clean-architecture: the methods depend on a port they own (dependency rule), and the world tools and the later `ToolRuntime` wrapper are adapters at the edge; plain result objects cross the boundary.
- pragmatic-programmer: DRY on the fit and near-miss rules (one module used by the validator and both methods); reversibility (the port lets Sprint 27 swap in real tools); no wrapper before the data can support it.
- clean-code: one concept per test, named constants (`NEAR_MISS_MAX_OVER_MINUTES`, the shortlist cut of 3), no magic numbers.
