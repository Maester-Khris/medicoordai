# Address lookup: type an address, the map opens there (design)

Sprint 25 (Natural Language and Lookup), spec S3. Branch `feat/natural-language-and-lookup`. Status: **draft, awaiting approval**. Size: small to medium; one backend route, one hook, one component, a few lines in the map's anchor code.

## Intent
Anyone, logged in or not, types an address or area on the landing page. The app finds the place and opens the map there with the nearby facilities, the same view the map already shows after a user drops a pin. No chat, no LLM, no login.

This is the first, simplest case of the later text-driven map navigation (a text command in, a map change out). Both must share one seam, the map **anchor**, so the lookup is not rebuilt later.

## What already exists (read from the code)
- `useAnchor` (webapp/src/hooks/useAnchor.ts) holds the map's reference point: `gps`, `manual_pin` or `default`. A manual pin beats GPS. `UserAnchor` is in `shared/types.ts`.
- `useProximitySearch(anchor, ...)` fetches facilities around any anchor from `GET /facilities/nearby`. In demo mode that route filters the in-memory facility list, needs no auth and spends no Geoapify credit.
- `MapPanel` is memoized and owns the anchor; `placePin(lat, lng)` is how a map click sets a pin.
- `services/rate_limit.py` hashes the IP into a Redis key per window, with one shared 600 s window and a bucket table. `services/geoapify_limiter.py` is a per-process token bucket for the Routing API.
- The backend has **no runtime geocode function** (only the one-off facility enrichment script).
- The `events` table needs a guest id and a session, so it cannot hold anonymous lookups.
- The landing page's hidden block (`SHOW_OMNI_INPUT`, `LandingPage.tsx:338`) is a canned simulation for the later agentic navigation. It stays hidden and untouched.

## Goals
- A visitor with no account gets from "typed address" to "map centred there with nearby facilities and waits" in one submit.
- One new route, `POST /geocode`, that only turns text into a place. Facilities come from the existing `/facilities/nearby` call the map already makes.
- Geoapify credits are protected by: submit-only (no autocomplete), a per-IP limit, a global daily cap and a result cache.
- No personal data kept: no query text in events or logs, no raw IP stored.
- Off at deploy behind its own flag; the 911 note and the Geoapify and OpenStreetMap attributions are shown.

## Non-goals
- Directions, routing, ETAs, the chat, any LLM call, autocomplete, saved places, and the text-to-map command layer. A command type for the later navigation is not built now; the anchor is the seam.
- Any change to the hidden omni-input block.
- Deploy, staging database, MCP wrapper: out of scope here (everything stays local this sprint).

## Design

### Shared types (first, per project rule)
In `shared/types.ts`:
```ts
export interface GeocodeRequest { text: string }              // 1..120 chars after trim
export interface GeocodeResult { lat: number; lng: number; label: string }
export type GeocodeErrorCode = 'not_found' | 'busy' | 'daily_cap' | 'disabled'
export interface GeocodeError { code: GeocodeErrorCode; retry_after?: number }
```
`AppConfig` (backend `models.py` and the shared type) gains `lookup_enabled: boolean`. The landing page hides the box when it is false. Mirror the Pydantic models in `backend/models.py` and document the route in `docs/API.md`.

### Backend: `POST /geocode`
Public: no auth, no guest id. Order of checks:
1. Flag `LOOKUP_ENABLED` off: 404 `disabled`.
2. Validate: trim, 1..120 characters, no control characters; else 422.
3. Per-IP limit (below): over the limit gives 429 `busy` with `Retry-After`.
4. Normalize the text (lower case, collapse whitespace, strip punctuation) and look it up in the cache. A hit returns at once and spends no credit.
5. On a miss, take one credit from the global daily counter. At the cap: 429 `daily_cap`. Cached answers keep working at the cap.
6. Call the Geoapify forward-geocode endpoint, `limit=1`, restricted to the Greater Toronto Area rectangle (`LOOKUP_BBOX`, default roughly lng -80.2..-78.8, lat 43.4..44.1) with a proximity bias to downtown. One credit.
7. No result, or a result outside the rectangle (checked again in our code): 404 `not_found`, message "We could not find that in the Greater Toronto Area". Cache this answer for 1 hour so retries do not burn credits.
8. Success: return `{lat, lng, label}`; cache for 30 days.

A Geoapify error, timeout (3 s) or quota response gives 503 and counts nothing as cached. The Geoapify key is read server-side from the existing configuration; the browser never sees it.

New service module `services/geocode.py` (the Geoapify call, normalization, cache) and a small router. The route does not call the existing Routing limiter: geocode and routing share the plan's daily credit pool, so the lookup cap (`LOOKUP_DAILY_CAP`, default 1,000 of the 3,000) leaves the rest for chat routing.

### Rate limiting (approved: per-IP, global cap, cache)
- **Per IP:** a `lookup` bucket, **20 per minute**, through the existing hashed-IP Redis check. `rate_limit.py` gets a window per bucket (60 s for `lookup`, 600 s unchanged for the others) and the bucket needs no guest limit. The 20 is a starting value, set by an environment setting; to be reviewed after real use.
- **Global daily cap:** a Redis counter per UTC day, incremented on cache misses only. Default 1,000, setting `LOOKUP_DAILY_CAP`.
- **Cache:** Redis, normalized-query key, values `{lat, lng, label}`; Geoapify permits storing results as long as attribution is kept.
- If Redis is unreachable the limiter allows requests (existing behaviour) but the geocode route refuses cache-miss calls, so a Redis outage cannot spend credits without a cap: 503.

### Measurement (the lookup part of T4)
A new table `lookup_events` in `migrations/postgres/versions` (next free revision): `id`, `day` date, `caller` text, `outcome` text (`resolved`, `not_found`, `cache_hit`, `busy`, `daily_cap`), `created_at`. `caller` is a hash of the IP with a server-side daily salt, so it can count distinct callers within a day but cannot be reversed or followed across days. No query text, coordinates or label is stored. The backend role gets insert and select only, as for the other demo tables. The sprint's "10 or more lookups from 3 or more people" check reads distinct callers per day and total lookups; with a daily salt the people count is per day, not across days (a stated limit).

### Frontend
- `LookupBox` component (small, own local state, memoized): one input, a submit button, an inline error line, the 911 note ("In an emergency call 911"), the "Powered by Geoapify" link and the OpenStreetMap credit. It replaces nothing: it sits below the "Try it free" buttons, next to the untouched hidden block. It renders only if `/config` says `lookup_enabled`.
- `useGeocode` hook: posts to `/geocode`, returns `{status, result, error}`. It disables submit while a request is in flight and ignores a second submit of the same text.
- On success from the landing page: `navigate('/app?lat=…&lng=…')`. Coordinates are rounded to 4 decimals (about 11 m); the label and the typed text are **not** put in the URL.
- `lib/lookupAnchor.ts` parses and validates `lat` and `lng` from the URL (finite numbers, inside the Greater Toronto Area rectangle; otherwise ignored, with a window guard for the prerender build). `useAnchor` takes it as the initial manual pin. A lookup pin beats GPS by the existing priority rule.
- `App.tsx`: the GPS-denied modal is not shown when the visitor arrives with a lookup anchor.
- Later the same `LookupBox` can sit in the app's map header and call `placePin` directly; the later text navigation ends at the same `placePin` plus filters.

### Performance
The anchor stays local to `MapPanel` (memoized). The lookup result travels in the URL, not in app-level state, so no re-render outside the map. `LookupBox` loads with the landing page and pulls in no map code. One new request per submit, nothing on keystrokes.

### Privacy and logging
No query text in logs, Sentry events or `lookup_events`. The IP is hashed before use as a key and is never written to Postgres. The cache holds addresses without any person attached and expires.

## Errors the user sees
- `not_found`: "We could not find that in the Greater Toronto Area. Try a street address or a neighbourhood."
- `busy`: "Too many lookups. Try again in N seconds."
- `daily_cap`: "Lookup is busy today. Try again tomorrow, or use the chat." Cached places still resolve.
- 503: "Lookup is unavailable right now."

## Testing
- Backend (pytest, Geoapify mocked): validation, flag off, cache hit costs no credit, miss costs one, cap refuses misses but serves cache, `not_found` cached for an hour, out-of-area result rejected, per-IP limit and its 60 s window, Redis down refuses misses, event rows written with no text.
- Frontend (vitest): `lookupAnchor` parsing and rejection of bad or out-of-area values, `LookupBox` states (idle, loading, error, success navigates), hidden when the flag is off, `useAnchor` initial pin and priority over GPS.
- The existing nightly eval gate is not affected (no LLM path); no sentinel changes.

## Decisions taken (with the user)
Lookup is geocode plus the existing nearby filter only; open to anyone; shown on the landing page below the entry buttons with the result on the map; per-IP 20 a minute with the global daily cap and the cache; 911 note kept; everything local this sprint; the sprint goals stay as written.

## Open items (small)
- Per-IP value and the 1,000 daily cap are starting values, to review after real use.
- Production-use terms conflict between Geoapify's Terms (v5) and its pricing page: optional email to confirm before any deploy.
- The exact attribution placement was not confirmed from Geoapify's pages; follow the pricing page wording ("Powered by Geoapify" link near the results).
