# Address Lookup Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A visitor, logged in or not, types an address on the landing page and the map opens centred there with the nearby facilities.

**Architecture:** One public route `POST /geocode` turns text into `{lat, lng, label}` (cache, per-IP limit, global daily cap, Geoapify forward geocode). The webapp passes the result to `/app` as `?lat&lng`, which `useAnchor` takes as its initial manual pin; the map's existing nearby search does the rest. Counters go to a new session-less `lookup_events` table.

**Tech Stack:** FastAPI, httpx, Redis (existing `redis_client`), Postgres via `demo_db` + alembic, React 18, Vite, TypeScript strict, vitest.

**Spec:** `docs/superpowers/specs/2026-11-22-address-lookup-design.md`

**Lenses applied:** clean-architecture (the route only orchestrates; `services/geocode.py` holds the Geoapify and cache details), pragmatic-programmer (tracer first: Tasks 1-5 end to end before UI; no abstraction for the later navigation), release-it (timeout, cap, fail closed without Redis, flag off at deploy), TDD (test first in every task), frontend-design (the box reuses the landing page's existing look; no new visual direction).

## Global Constraints
- Python via `source /home/niki/Documents/workenv/pydev/bin/activate`; env via `doppler run --` unless already exported.
- Type hints on all signatures; Pydantic models for request/response; the matching type in `shared/types.ts` exists first.
- TypeScript strict, no `any`, props interfaces defined; no new npm package and no new Python dependency.
- Settings: `LOOKUP_ENABLED` (default off), `LOOKUP_DAILY_CAP` (default 1000), `LOOKUP_BBOX` (default `-80.2,43.4,-78.8,44.1`, lng/lat min/max), per-IP 20 per 60 s in bucket `lookup`.
- Geoapify: forward geocode, `limit=1`, timeout 3 s total; same Geoapify key and base-URL settings `routing.py` already reads. Never log or store the query text; never write the IP anywhere but as a salted hash.
- Cache: 30 days for a hit, 1 hour for `not_found`. Cache hits cost no credit. Over the daily cap, cached answers still resolve.
- Commits: conventional, one logical commit per task, **each needs the user's explicit approval**, no AI attribution. Never on `main` or `preview`.
- Severity schema untouched. The hidden `SHOW_OMNI_INPUT` block stays untouched.

## Review Focus
- Query that is only punctuation or spaces after normalizing: 422, no credit spent (Task 3).
- Same address typed with different case or spacing: one credit, then cache hits (Task 3).
- Geoapify returns a point outside the rectangle, or an empty list: `not_found` (Task 3).
- Redis unreachable on a cache miss: 503 and no Geoapify call, so credits cannot be spent uncapped (Task 3).
- Double-click on submit: exactly one request (Task 6).
- Garbage `lat`/`lng` in the `/app` URL: ignored, normal GPS flow, no crash (Task 5).

## File Structure
- Create `backend/services/geocode.py`, `backend/services/lookup_events.py`, `backend/routers/geocode.py`, `migrations/postgres/versions/20261123_0006_lookup_events.py`
- Modify `backend/services/rate_limit.py`, `backend/config.py`, `backend/models.py`, `backend/main.py`, `shared/types.ts`, `docs/API.md`, `webapp/src/lib/config.ts`, `webapp/src/hooks/useAnchor.ts`, `webapp/src/components/map/MapPanel.tsx`, `webapp/src/App.tsx`, `webapp/src/pages/LandingPage.tsx`
- Create `webapp/src/lib/lookupAnchor.ts`, `webapp/src/lib/geocode.ts`, `webapp/src/hooks/useGeocode.ts`, `webapp/src/components/landing/LookupBox.tsx` (each with a `.test.ts(x)` beside it)

Suggested executors (budget-router): Tasks 2-5 backend and 6-7 frontend are agy candidates once their tests are committed; Task 1 and the final review stay with Claude. Decide per task when reached.

---

### Task 1: Types, config flag, settings, API doc
**Files:** Modify `shared/types.ts`, `backend/models.py`, `backend/config.py`, `webapp/src/lib/config.ts`, `docs/API.md`; Test `backend/tests/test_config.py`, `backend/tests/test_models.py`

**Interfaces — Produces:**
- `shared/types.ts`: `GeocodeRequest {text: string}`, `GeocodeResult {lat: number; lng: number; label: string}`, `GeocodeErrorCode = 'not_found' | 'busy' | 'daily_cap' | 'disabled' | 'unavailable'`, `GeocodeError {code: GeocodeErrorCode; retry_after?: number}`; `AppConfig.lookup_enabled: boolean`.
- `models.py`: `GeocodeRequest` (`text: str`, stripped, 1..120 chars, no control characters), `GeocodeResult`, `AppConfig.lookup_enabled: bool`.
- `config.py`: `lookup_enabled() -> bool`, `lookup_daily_cap() -> int`, `lookup_bbox() -> tuple[float, float, float, float]` (falls back to the default on a malformed value, with one warning, like `env_int`), `lookup_caller_salt() -> str | None`.

- [ ] **Step 1: Failing tests** — `test_config.py`: `lookup_enabled()` false by default and true for `LOOKUP_ENABLED=true`; `lookup_daily_cap()` is 1000 by default, honours an override, falls back on `"abc"`; `lookup_bbox()` returns the default tuple for malformed input. `test_models.py`: `GeocodeRequest(text="  100 Queen St W ")` gives `"100 Queen St W"`; `""`, 121 chars and `"a\x00b"` raise `ValidationError`; `AppConfig` serializes `lookup_enabled`.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_config.py tests/test_models.py -q`; expect the new tests to fail.
- [ ] **Step 3:** Add the types in `shared/types.ts` first, then the Pydantic models and config helpers. `get_config()` in `routers/demo.py` fills `lookup_enabled=lookup_enabled()`. `DEFAULT_CONFIG` in `webapp/src/lib/config.ts` gets `lookup_enabled: false`. Document `POST /geocode` (request, 200 body, the five error codes with status 404/422/429/429/503, `Retry-After`) and the new `/config` field in `docs/API.md`.
- [ ] **Step 4:** Run the same pytest command plus `cd webapp && npx tsc -b`; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: add the lookup flag, settings and geocode types`

### Task 2: Per-bucket rate-limit window
**Files:** Modify `backend/services/rate_limit.py`; Test `backend/tests/test_rate_limit.py`

**Interfaces — Consumes:** existing `check_rate_limit`, `_BUCKET_SETTINGS`, `FakeRedis` in the test file. **Produces:** `window_seconds(bucket: str) -> int` (60 for `lookup`, `WINDOW_SECONDS` otherwise); `check_rate_limit(guest_id: str | None, ip: str, ...)` where `None` skips the guest key; bucket `lookup` with settings `RATE_LIMIT_LOOKUP_IP` default 20.

- [ ] **Step 1: Failing tests:** `test_lookup_bucket_allows_20_then_refuses_per_minute` (21st call in one window returns a retry value between 1 and 60); `test_lookup_window_rolls_after_60_seconds` (call 21 at `now+61` passes); `test_none_guest_id_counts_only_the_ip_key`; `test_chat_and_routes_windows_stay_600_seconds`.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_rate_limit.py -q`; expect the new tests to fail.
- [ ] **Step 3:** Implement: window length from `window_seconds(bucket)` in the key index, the TTL and the retry maths; skip the guest key when `guest_id is None`.
- [ ] **Step 4:** Run the file again plus `pytest tests/test_routes_router.py tests/test_chat.py -q`; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: give the lookup bucket its own 60 second rate-limit window`

### Task 3: Geocode service
**Files:** Create `backend/services/geocode.py`; Test `backend/tests/test_geocode_service.py`

**Interfaces — Consumes:** `config.lookup_bbox()`, `config.lookup_daily_cap()`, `services.wait_times.redis_client`, `models.GeocodeResult`. **Produces:**
- `normalize_query(text: str) -> str` (lower case, punctuation to spaces, whitespace collapsed; may return `""`).
- `class GeocodeFailure(Exception)` with `.code: Literal["not_found", "daily_cap", "unavailable"]`.
- `async def geocode(text: str, *, transport: httpx.AsyncBaseTransport | None = None, now: float | None = None) -> tuple[GeocodeResult, bool]` returning `(result, from_cache)`; raises `ValueError` for an empty normalized query and `GeocodeFailure` otherwise.
- Keys: `geocode:cache:<sha256(normalized)[:32]>` and `geocode:credits:<YYYYMMDD UTC>` (expire 2 days, incremented only on a miss, before the HTTP call).

- [ ] **Step 1: Failing tests** (fake Redis, `httpx.MockTransport`): `test_hit_returns_cached_and_spends_nothing`; `test_miss_calls_geoapify_once_and_caches_30_days`; `test_case_and_spacing_variants_share_one_credit`; `test_punctuation_only_query_raises_value_error_with_no_call`; `test_result_outside_bbox_is_not_found_and_cached_one_hour`; `test_empty_features_is_not_found`; `test_daily_cap_blocks_a_miss_but_still_serves_a_cached_query`; `test_redis_down_on_miss_raises_unavailable_without_http_call`; `test_geoapify_timeout_or_5xx_raises_unavailable_and_caches_nothing`; `test_request_carries_limit_1_bbox_filter_and_proximity_bias` (assert on the captured request URL parameters).
- [ ] **Step 2:** Run `cd backend && pytest tests/test_geocode_service.py -q`; expect the new tests to fail.
- [ ] **Step 3:** Implement `services/geocode.py` per the interfaces; the Geoapify call is `GET <base>/v1/geocode/search` with `text`, `limit=1`, `format=json`, `filter=rect:<lng1>,<lat1>,<lng2>,<lat2>`, `bias=proximity:<downtown lng>,<downtown lat>`; build the base URL and read the key the way `routing.py` does. Re-check the bbox on the returned point. Never log `text`.
- [ ] **Step 4:** Run the file again; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: add the geocode service with cache and daily credit cap`

### Task 4: `lookup_events` table and recorder
**Files:** Create `migrations/postgres/versions/20261123_0006_lookup_events.py`, `backend/services/lookup_events.py`; Test `backend/tests/test_lookup_events.py`

**Interfaces — Produces:** `caller_hash(ip: str, day: str, salt: str) -> str` (hex sha256 of salt, day and IP); `def record(ip: str, outcome: Outcome) -> None` where `Outcome = Literal["resolved","cache_hit","not_found","busy","daily_cap"]`. `record` never raises: it logs a warning and returns when the salt is unset or the database call fails, and it never receives the query text.

- [ ] **Step 1: Failing tests:** `test_caller_hash_is_stable_within_a_day_and_changes_across_days`; `test_caller_hash_does_not_contain_the_ip`; `test_record_inserts_day_caller_outcome_only` (patched `demo_db.execute`; assert the SQL parameters hold no text beyond those three); `test_record_without_salt_skips_and_does_not_raise`; `test_record_swallows_database_errors`.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_lookup_events.py -q`; expect failure.
- [ ] **Step 3:** Migration `0006` (down revision `0005`, follow the 0004 pattern for the role and grants): table `lookup_events(id bigint identity pk, day date not null, caller text not null, outcome text not null check (outcome in (...)), created_at timestamptz not null default now())`, index on `(day)`, app role gets `select, insert` only. Implement the recorder with `demo_db.execute`.
- [ ] **Step 4:** Run the test file; apply the migration to the local demo database (`doppler run -- alembic -c migrations/postgres/alembic.ini upgrade head`; confirm the path in the repo's alembic config first) and check the table exists.
- [ ] **Step 5:** Commit (after approval): `feat: add the lookup_events table and a recorder that stores no query text`

### Task 5: `POST /geocode` router
**Files:** Create `backend/routers/geocode.py`; Modify `backend/main.py` (include the router next to `routes_router`); Test `backend/tests/test_geocode_router.py`

**Interfaces — Consumes:** Tasks 1-4. **Produces:** `POST /geocode` returning `GeocodeResult` (200) or `{"code": ...}` bodies: flag off 404 `disabled`; invalid body 422; rate limit 429 `busy` + `Retry-After` (reuse `busy_response`); `GeocodeFailure` mapped as `not_found` 404, `daily_cap` 429, `unavailable` 503. Order: flag, validate, IP limit (`check_rate_limit(None, client_ip(request), bucket="lookup")` in a threadpool), `geocode()`, record outcome. No auth dependency.

- [ ] **Step 1: Failing tests** (TestClient, `geocode` and `check_rate_limit` patched): flag off gives 404 `disabled` and no service call; 422 on empty and 121-char text; over-limit gives 429 `busy` with `Retry-After` and no service call; success returns the body and records `resolved`; cache hit records `cache_hit`; each failure maps to its status and records its outcome; `test_no_actor_or_guest_header_is_required`; `test_query_text_never_reaches_record_or_logs` (caplog and the recorder mock).
- [ ] **Step 2:** Run `cd backend && pytest tests/test_geocode_router.py -q`; expect failure.
- [ ] **Step 3:** Implement the router as an orchestrator only; no Geoapify or Redis detail in it.
- [ ] **Step 4:** Run `cd backend && pytest -q` (the whole suite) and `ruff check`; expect green, and report any failure by name even if unrelated.
- [ ] **Step 5:** Commit (after approval): `feat: add the public POST /geocode route behind the lookup flag`

### Task 6: Lookup anchor in the webapp
**Files:** Create `webapp/src/lib/lookupAnchor.ts`; Modify `webapp/src/hooks/useAnchor.ts`, `webapp/src/components/map/MapPanel.tsx`, `webapp/src/App.tsx`; Test `lookupAnchor.test.ts`, `useAnchor.test.ts`, App GPS-modal test

**Interfaces — Produces:** `parseLookupAnchor(search: string): {lat: number; lng: number} | null` (both finite, lat within ±90, lng within ±180, else `null`); `readLookupAnchor(): {lat: number; lng: number} | null` (reads `window.location.search`, `null` when `window` is undefined, for the prerender build); `lookupUrl(lat: number, lng: number): string` returns `/app?lat=<4 decimals>&lng=<4 decimals>`; `useAnchor(gps: Coords | null, initialPin: {lat: number; lng: number} | null = null)`.

- [ ] **Step 1: Failing tests:** `parseLookupAnchor("?lat=43.6532&lng=-79.3832")` gives the pair; `"?lat=abc&lng=1"`, a missing key, `lat=91`, and `lat=NaN` give `null`; `lookupUrl(43.653212, -79.38321)` gives `/app?lat=43.6532&lng=-79.3832`; `useAnchor` with an initial pin returns source `manual_pin` even when GPS exists, and `clearPin` falls back to GPS; with `showGpsModal` conditions, a lookup anchor suppresses the modal.
- [ ] **Step 2:** Run `cd webapp && npx vitest run src/lib/lookupAnchor.test.ts src/hooks/useAnchor.test.ts`; expect failure.
- [ ] **Step 3:** Implement. `MapPanel` reads the lookup anchor once at mount (lazy state) and passes it to `useAnchor`; `App.tsx` computes `hasLookupAnchor` once and adds `&& !hasLookupAnchor` to `showGpsModal`. Bounds are deliberately not re-checked client-side (the server already enforced the area, and a tampered URL only moves the user's own map): a deviation from the spec text, noted in the task summary.
- [ ] **Step 4:** Run `cd webapp && npx vitest run && npx tsc -b`; expect green.
- [ ] **Step 5:** Commit (after approval): `feat: open the map at a pin passed in the URL`

### Task 7: LookupBox on the landing page
**Files:** Create `webapp/src/lib/geocode.ts`, `webapp/src/hooks/useGeocode.ts`, `webapp/src/components/landing/LookupBox.tsx`; Modify `webapp/src/pages/LandingPage.tsx`; Test beside each

**Interfaces — Consumes:** `lookupUrl` (Task 6), `GeocodeResult`/`GeocodeErrorCode` (Task 1). **Produces:**
- `postGeocode(text: string): Promise<GeocodeResult>`, throwing `GeocodeApiError {code: GeocodeErrorCode | 'network'; retryAfter?: number}`; base URL pattern as in `lib/config.ts`.
- `useGeocode(): {status: 'idle' | 'loading' | 'error'; error: GeocodeApiError | null; submit: (text: string) => Promise<GeocodeResult | null>}`; ignores a submit while loading.
- `LookupBox` (memoized, no props): one input, a "Find" button disabled while loading, an inline error line, the 911 note, "Powered by Geoapify" and OpenStreetMap attribution links; on success `navigate(lookupUrl(lat, lng))`.
- Copy: `not_found` "We could not find that in the Greater Toronto Area. Try a street address or a neighbourhood."; `busy` "Too many lookups. Try again in {n} seconds."; `daily_cap` "Lookup is busy today. Try again tomorrow, or use the chat."; other "Lookup is unavailable right now."

- [ ] **Step 1: Failing tests:** `postGeocode` maps each status/code to `GeocodeApiError` and a rejected fetch to `network`; `useGeocode` makes one request on a double submit; `LookupBox` renders nothing special when idle, shows the exact copy per error, navigates to `/app?lat=…&lng=…` on success, never puts the typed text in the URL, shows the 911 note and both attribution links; `LandingPage` renders the box only when `lookup_enabled` is true and leaves the hidden omni block absent.
- [ ] **Step 2:** Run `cd webapp && npx vitest run src/components/landing src/hooks/useGeocode.test.ts src/lib/geocode.test.ts`; expect failure.
- [ ] **Step 3:** Implement, reusing the landing page's existing input and button classes; mount the box under the "Try it free" row (above the hidden block) behind `config.lookup_enabled`.
- [ ] **Step 4:** Run `cd webapp && npx vitest run && npx tsc -b && npm run lint`; expect green.
- [ ] **Step 5:** Commit (after approval): `feat: add the address lookup box to the landing page`

### Task 8: End-to-end check and close-out
- [ ] **Step 1:** Local run with `LOOKUP_ENABLED=true`, a daily cap of 5 and the salt set: type a real Toronto address on `/`, confirm `/app?lat=…&lng=…` opens with the pin and nearby facilities, no GPS modal; repeat the same address (cache, no credit); type a Paris address (not_found); exceed 5 misses (daily_cap, cached still works); check `lookup_events` has rows with no text. Use the browser rules in memory (user's Chrome, no logins).
- [ ] **Step 2:** `graphify update .`; full `pytest -q`, `npx vitest run`, `npx tsc -b`; report any failure by name.
- [ ] **Step 3:** Update the sprint changelog entry for S3/T5/T4-lookup (only on the user's say-so, per the handoff).
