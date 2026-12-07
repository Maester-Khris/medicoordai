# API Contract — MediCoord AI

All types referenced here are defined in `shared/types.ts` (TypeScript) and mirrored as Pydantic models in `backend/models.py`. When these diverge, `shared/types.ts` is the source of truth.

Any change to an endpoint, request shape, or response shape in this file requires a corresponding update to both `shared/types.ts` and `backend/models.py` before implementation begins.

---

## Base URLs

| Environment | Frontend origin | Backend base URL |
|---|---|---|
| Local dev | `http://localhost:5173` | `http://localhost:8000` |
| Vercel preview | `https://<branch>.medicoord.vercel.app` | `https://medicoordai-staging-production.up.railway.app` (Railway staging) |
| Production | `https://medicoord.vercel.app` | Railway production service domain (see Railway dashboard) |

CORS: The backend allows requests from Vercel preview URLs and the production frontend origin. Configured in `backend/main.py`.

---

## Endpoints — Phase 1

### POST `/triage`

The primary endpoint. Accepts a user's symptom message and location, returns a structured triage result with routing information.

**Request**
```json
{
  "message": "I've had a sharp chest pain for the last 20 minutes and my left arm feels numb",
  "lat": 43.6532,
  "lng": -79.3832
}
```

| Field | Type | Required | Notes |
|---|---|---|---|
| `message` | `string` | Yes | Raw user input, 1–2000 chars |
| `lat` | `number` | Yes | User latitude from browser geolocation |
| `lng` | `number` | Yes | User longitude from browser geolocation |

**Response `200`**
```json
{
  "severity": "emergent",
  "reasoning": "Chest pain with left arm numbness is a classic presentation of acute myocardial infarction. Immediate emergency care is required.",
  "facility": {
    "id": "uuid",
    "name": "Toronto General Hospital",
    "category": "hospital",
    "source_facility_type": "general",
    "accepted_severity": ["emergent", "urgent", "moderate", "routine"],
    "address": "200 Elizabeth St, Toronto, ON M5G 2C4",
    "lat": 43.6590,
    "lng": -79.3887,
    "source": "odhf"
  },
  "travelMinutes": 6,
  "distanceKm": 1.2,
  "toolTrace": [
    { "tool": "classify_severity", "status": "done", "durationMs": 820 },
    { "tool": "route_matrix", "status": "done", "durationMs": 340 }
  ]
}
```

| Field | Type | Notes |
|---|---|---|
| `severity` | `Severity` | One of `routine \| moderate \| urgent \| emergent` |
| `reasoning` | `string` | Plain-language explanation for the recommendation |
| `facility` | `Facility` | Selected facility object |
| `travelMinutes` | `number` | Estimated driving time from user to facility |
| `distanceKm` | `number` | Driving distance |
| `toolTrace` | `ToolTrace[]` | Ordered log of tools called — used by frontend progress UI |

**Response `422`** — Validation error (malformed request body)
```json
{
  "detail": [{ "loc": ["body", "lat"], "msg": "field required", "type": "value_error.missing" }]
}
```

**Response `503`** — LLM provider or Geoapify unavailable
```json
{
  "error": "upstream_unavailable",
  "message": "Classification service unavailable. Please try again.",
  "retryAfterSeconds": 5
}
```

---

### GET `/health`

Liveness check. Used by Railway to confirm the service is running.

**Response `200`**
```json
{ "status": "ok", "llmProvider": "groq", "demoMode": true }
```

`"stubbed": true` is added when `GROQ_BASE_URL` or `GEOAPIFY_BASE_URL` is set. That is only
ever the case on the staging service during a load test.

---

### GET `/config`

Public runtime configuration (`AppConfig`) fetched by the web app on startup.

| Field | Type | Default / Notes |
|---|---|---|
| `demo_mode` | `boolean` | Whether guest demo mode is enabled |
| `starter_prompts` | `string[]` | Suggested prompts shown on the landing screen |
| `downtown_fallback` | `{ lat: number, lng: number }` | Default city-center fallback coordinates |
| `modes_enabled` | `TravelModeKey[]` | Enabled travel modes (`car`, `bike`, `bus`, `walk`) |
| `routes_up_front` | `number` (optional) | Candidates routed up front |
| `lookup_enabled` | `boolean` | Whether `POST /geocode` is enabled |
| `map_nav_mode` | `"off" \| "shadow" \| "enforce"` | Map navigation rollout mode, default `"off"` |
| `chat_restore_mode` | `"off" \| "enforce"` | Chat session restore mode, default `"off"` |

---

### POST `/routes`

Travel routes from the caller's position to up to three candidate facilities, for one travel
mode. One Geoapify Routing call per candidate, made in parallel by the backend. The browser never
calls Geoapify.

**Auth:** guest (`X-Guest-Id`) under `DEMO_MODE`, otherwise a signed-in user.
**Rate limit (guests):** 60 per guest and 180 per IP per 600 s, separate from the chat limit.

Request:

```json
{ "origin": { "lat": 43.6532, "lng": -79.3832 }, "facility_ids": ["<id>", "<id>"], "mode": "bike" }
```

`facility_ids`: 1 to 3, unique, resolved against the server's facility list. `mode`: `car`,
`bike`, `bus` or `walk` (Geoapify `drive`, `bicycle`, `transit`, `walk`). `severity` (optional):
the triage severity. The web app sends the recommended facility only (`routes_up_front` in
`/config`), and another candidate when the guest selects it.

**Geoapify budget.** The server makes at most `GEOAPIFY_RATE_PER_SECOND` Geoapify calls per
second per process. Past that, a request whose `severity` is `urgent` or `emergent` is still
routed; any other request is answered with `"estimated": true` on each route: `eta_minutes` and
`distance_km` come from the straight-line distance and `geometry` is null.

**Bus.** A `bus` request asks Geoapify for step types (`details=instruction_details`). Geoapify can
answer a transit request with a walking-only route (HTTP 200, no transit step); that facility is
returned as no route (nulls), the same as a failed call, so a walking time is never shown as a bus
trip. A bus time has no departure time: the web app shows a routed bus time as "N min (typical)".

Response 200:

```json
{
  "mode": "bike",
  "routes": [
    { "facility_id": "<id>", "eta_minutes": 34, "distance_km": 9.8, "geometry": [[43.65, -79.38], [43.66, -79.39]], "estimated": false },
    { "facility_id": "<id>", "eta_minutes": null, "distance_km": null, "geometry": null, "estimated": false }
  ],
  "fastest_facility_id": "<id>"
}
```

`geometry` is a list of `[lat, lng]` pairs. A candidate that could not be routed has nulls.

| Status | Meaning |
|---|---|
| 422 | Invalid body, or a mode that is not enabled |
| 404 | A facility id is unknown |
| 429 | Guest over the routes limit (`{"code": "busy", "retry_after": <seconds>}`) |
| 502 | No candidate could be routed |
| 503 | Routing not configured, or the facility list is not loaded |

### POST `/geocode`

Turns an address typed on the landing page into a point. Public: no guest id and no sign-in.
On unless `LOOKUP_ENABLED` is set to false (then 404 `disabled`); `/config` reports it as `lookup_enabled`.
Results are cached 30 days (a miss for an unknown address, 1 hour). Only cache misses cost a
Geoapify credit, up to `LOOKUP_DAILY_CAP` per UTC day; cached answers still resolve past the cap.
The query text is never logged or stored.

**Rate limit:** 20 per IP per 60 s (`RATE_LIMIT_LOOKUP_IP`).

Request: `{ "text": "100 Queen St W" }` (1 to 120 characters, no control characters).

Response 200: `{ "lat": 43.6525, "lng": -79.3841, "label": "100 Queen St W, Toronto, ON" }`

Errors, each with body `{ "code": ... }`:

| Status | `code` | When |
|---|---|---|
| 404 | `disabled` | Lookup is off |
| 404 | `not_found` | No result inside `LOOKUP_BBOX` |
| 422 | none (validation) | Empty, too long, control characters, or only punctuation |
| 429 | `busy` | Per-IP limit; `Retry-After` is set |
| 429 | `daily_cap` | Daily credit cap reached and the address is not cached |
| 503 | `unavailable` | Geoapify failed or Redis is unreachable on a miss |

### POST `/map/plan`

Converts a typed map navigation query into a validated `MapNavPlan` (or a code-owned `red_flag`
response with the nearest hospitals).

**Flag behavior:** when `MAP_NAV_MODE=off`, returns `404 {"code": "disabled"}`.
**Auth:** guest (`X-Guest-Id`) or signed-in user.
**Rate limit:** rate-limited with `429` (`BusyResponse`) in a separate `map_plan` bucket.

**Request (`MapNavRequest`)**
```ts
{ "query": string, "anchor"?: { "lat": number, "lng": number } | null, "has_user_coords"?: boolean }
```

**Privacy rule:** coordinates and query text appear in the request body only — never in URLs or
logs.

**Response `200` (`MapNavResponse`)**
```ts
{
  "outcome": "plan" | "red_flag" | "empty" | "unavailable",
  "plan": MapNavPlan | null,
  "nearby_hospitals": FacilityCandidate[],
  "reason"?: "unsupported_place" | "kind_not_in_data" | null
}
```

| Status | `code` | Meaning |
|---|---|---|
| 404 | `disabled` | `MAP_NAV_MODE=off`, or `shadow` and the caller is not internal |
| 429 | `busy` | `map_plan` bucket limit (guest id and IP); `Retry-After` is set |

`reason` is `null` except with `empty`: `empty` with a `reason` was decided by code before any model call, `empty` without one means the model returned no plan.

`red_flag` is decided by code before any model call: the plan is `null` and `nearby_hospitals`
holds the nearest hospitals. `empty` and `unavailable` also carry no plan; the client then offers
the symptom chat. The client validates every plan again before running it. In `shadow` the route
answers only internal requests (`X-Internal`) and the client changes nothing on the map.

---

### POST `/events`

Guest-only measurement events. Body:

```json
{ "type": "mode_changed", "session_id": "<uuid>", "mode": "walk", "duration_ms": 840 }
```

| `type` | `session_id` | `mode` | `duration_ms` | `element_id` | Rows per session |
|---|---|---|---|---|---|
| `route_drawn` | required | optional | not allowed | not allowed | one |
| `mode_changed` | required | required | optional, 0–120000, browser time from click to redraw | not allowed | many |
| `summary_link_tapped` | required | not allowed | not allowed | required, `^[0-9]{3}(\.[0-9]+)?$` | many |
| `lookup_shown` | forbidden | not allowed | required, 0–120000, address lookup to result shown | not allowed | every row (no session) |
| `directions_tapped` | optional | not allowed | not allowed | not allowed | one when `session_id` is set; every row when omitted |
| `call_911_tapped` | optional | not allowed | not allowed | not allowed | one when `session_id` is set; every row when omitted |

Returns 204 (or 404 when `session_id` is given and does not belong to the guest).
`session_started`, `recommendation_shown` and `summary_shown` (`summary_kind`: `verified` or
`fallback`) are written by the server and cannot be posted; `summary_link_tapped` is the only
summary event clients may post.

### GET `/facilities`

The facility list with current wait times. Optional query parameters: `category`, `severity`,
`max_wait_minutes`.

The body is encoded once per data version (facility list and wait-time data) and filter set.
Response headers:

| Header | Meaning |
|---|---|
| `ETag` | Changes when the facility list, the wait-time data or a filter changes |
| `Cache-Control: max-age=N` | N seconds until the wait-time worker's next run, at least `MAP_MIN_MAX_AGE_SECONDS` |
| `X-Wait-As-Of` | Time of the worker's last successful run (ISO 8601). Absent when unknown |

A request with a matching `If-None-Match` gets `304` with the same headers and no body. The match is
weak (RFC 9110): `W/"…"` matches `"…"`, and a comma-separated list matches if any tag does, because
the hosting proxy compresses the body and then sends our tag back to the browser as `W/"…"`.

### POST `/chat/message`: slot questions and tapped answers

Both fields are inert until `SLOT_BUTTONS_ENABLED=true` (default off).

- Response `question`: always present, `null` when the turn has no tappable question. Otherwise
  `{"slot_type": "onset", "options": [{"id": "just_now", "label": "Just now", "text": "It just started."}, ...]}`
  with options in display order for one of the three active slot types:
  - `pain_band`: `mild`, `moderate`, `severe`, `worst`
  - `duration`: `under_hour`, `few_hours`, `about_day`, `few_days`, `week_plus`
  - `onset`: `just_now`, `today`, `yesterday`, `few_days_ago`, `over_week`

  The question text itself is the assistant message; it is not stored on the message, so a reload
  shows the text without buttons.
- Request `answer` (optional): `{"slot_type": "onset", "option_id": "yesterday"}`. `content`
  must equal that option's `text`. A tap that does not match the table, or one sent while the flag
  is off, is handled as typed text. `yes_no_unsure` and unknown slot types are rejected (422).

Settings: `FOLLOWUP_STYLE` (`legacy` default, or `natural`: one question per turn) and
`SLOT_BUTTONS_ENABLED`. With both off, prompts, tools and responses are unchanged.

Guest events written by the server only, closed ids, never message text: `slot_asked`
(`slot_type`), `answer_tapped` (`slot_type`, `option_id`), and `summary_shown` (`summary_kind`:
`verified` or `fallback`). They cannot be posted to `/events`; `summary_link_tapped` is the only
summary event clients may post.

### POST `/chat/message`: situation summary

Inert until `SITUATION_SUMMARY_ENABLED=true` (default off). With the flag off the response is
unchanged except `summary: null`.

- Response `summary`: always present. `null` unless this is the final triage turn and a summary is
  shown. Otherwise `{"kind": "verified" | "fallback", "severity": "...", "evidence": [...], "closing": "..."}`.
  Each `evidence` item is `{"quote", "source", "source_url", "source_note", "claim", "element_id"}`, in
  the order the patient reads it: their own words, the source, then the claim.
- `verified`: a second model call proposed quotes and CTAS element ids, and code verified every one:
  the quote is in one of the patient's messages (the text returned is the patient's own), the id is in
  the closed set of 756 CTAS elements (a complaint is its `nacrs_code`, an indicator is
  `<nacrs_code>.<n>`) and was offered for this conversation, and the severity is the classifier's and
  not below the red-flag floor. The model's own text is never returned.
- `fallback`: a check failed. No evidence, only the fixed closing line.
- `null`: flag off, a capped or low-room conversation, no matching complaint, a timeout or provider
  error, or nothing worth citing. The reply, severity and facility are never changed by the summary.
- `source_url` is a verified page of the public CTAS Participant Manual (`#page=<PDF page>`), or `null`
  with the citation text in `source`. A COT 2012 element has no link and a `source_note` saying so. The
  summary is not stored on the message, so a reload shows none.
- The wording is fixed and never says what the patient has: "So we looked at the warning signs for: ...".
  For `emergent` the closing line carries the 911 line and nothing mentions 211.

Settings: `SITUATION_SUMMARY_ENABLED` and `SUMMARY_TIMEOUT_SECONDS`.

### POST `/chat/message`: sufficiency stop rule

Inert unless `TRIAGE_SUFFICIENCY` is `shadow` or `enforce` (default `off`: the fixed minimum-turn rule, the
prompt and the replies are unchanged). A typo falls back to `off`.

- `shadow`: the model also calls `report_facts`; the server verifies each reported fact against the
  patient's own words and logs one `sufficiency_shadow` event per turn (what the rule would have done).
  Nothing the patient sees changes.
- `enforce`: the turn is classified once every checklist item (eight universal safety items, plus the
  complaint's red-flag questions when a complaint code is reported) is answered or declined with a quote
  found in the patient's text, or at the follow-up cap. An open item is asked with a fixed question unless
  the model asked about that same item; the generic "tell me more" lines are never shown. At the cap with
  items still open a `routine` result is raised to `moderate` and the reply ends with a fixed line saying
  the safety questions could not be confirmed and an in-person check is the safe choice. `urgent` and
  `emergent` are never lowered, and an `emergent` result skips the gate.
- Result field `sufficiency` (internal, under `enforce` only): `{"covered": bool, "missing": [item ids],
  "asking": item id | null, "replaced_question": bool}`. Ids only, never patient text. The chat route does
  not return it yet, so clients do not see it; the type `SufficiencyDebug` in `shared/types.ts` is
  reserved for when it does.

### POST `/chat/message` when the server is busy

Past `MAX_TURNS_IN_FLIGHT` turns in flight in a process, a turn is refused at once with
`429 {"code": "busy", "retry_after": N}` (N is 3 to 5 seconds by default). Nothing is stored
and the guest's rate-limit allowance is not used, so the client sends the same message again.
A failed read of the conversation history answers `503`.

---

### POST `/facilities/nearby`

Body (JSON, no other keys): `lat` (-90 to 90), `lng` (-180 to 180), optional `radius_m` (default
5000, at least 1, capped at 50000), optional `category` (`hospital`, `ambulatory` or `residential`),
optional `max_wait_minutes` (0 or more). Returns up to 50 facilities, nearest first. A bad body
answers `422`. The point travels in the body so no URL or access log keeps coordinates. Under
`DEMO_MODE` the search runs on the in-memory facility list with a straight-line distance; the three
`eta_*_min` fields are fixed-speed estimates kept for the response shape and are not travel times
from a routing engine. Moving the search to PostGIS on the demo database is a later decision.

With `SHARED_TOOLS_ENABLED` on (default off), both the POST and the deprecated GET use that same
in-memory path in every mode, not only under `DEMO_MODE`. A cold or empty cache is reloaded first,
and the call answers `503` only when nothing loads. With the flag off the handler is unchanged.

### GET `/facilities/nearby` (deprecated)

Same search with `lat`, `lng`, `radius_m`, `category` and `max_wait_minutes` as query parameters,
which puts the point in the URL. Kept so older clients keep working; the web app uses the POST.
Remove it once no client calls it.

## Shared tools (Sprint 26, in-process only, flag `SHARED_TOOLS_ENABLED`, off by default)

Not exposed over HTTP yet (the HTTP routes and MCP come later). Contracts live in `backend/models.py`
and `shared/types.ts`; the runtime is `backend/services/shared_tools.py`.

- `search_facilities(origin, category, radius_km 1-50, max_wait_minutes, limit 1-50)`: nearest first
  from the in-memory list; each hit is `verified` (phone or opening hours present) or `unverified`.
- `get_facility_details(facility_ids, 1-10)`: input order kept, unknown ids in `not_found_ids`;
  no distance (no origin), `open_now` is always null for now.
- `get_travel_times(origin, facility_ids 1-5, mode, allow_estimate_fallback)`: each result has
  `status` `confirmed` (a live or recorded route for exactly this origin), `estimated` (straight-line
  estimate, never below 1 minute) or `unknown` (`minutes` is null, never 0), plus `source`, `reason`
  and `attempts`. `bus` is estimated with reason `mode_unverified` until
  `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` is on. With the flag on, a `bus` time is `confirmed` only
  when the route has at least one `Transit*` step; a walking-only route is `estimated` (straight-line,
  never the walking minutes) with reason `no_transit_step`. Geoapify's HTTP 400 ("No path could be
  found") gives reason `no_route` for every mode; other HTTP errors stay `provider_error`. The H3
  cache is never read by the tools.
- Display rule: show an estimate as "about N min (estimate)", never as a routed time; show nothing
  numeric for `unknown`. A confirmed `bus` time reads "about N min (typical)" (no departure time);
  "typical" is never used for car, bike or walk, and "live" is never used for transit. Priority comes from the server held triage state, never from a tool argument.
- Each run has its own call cap, route cap, deadline and retry budget. Routes retry once on 429, 5xx
  and transport errors. Traces and logs hold no coordinates, distances or minutes.

## Operations: metrics and settings

### GET `/metrics`

Prometheus text format. **Auth:** `Authorization: Bearer <METRICS_BEARER_TOKEN>`. Answers 503
when the token is not configured and 403 on a wrong one. Grafana Cloud scrapes this endpoint
(Metrics Endpoint integration); the API pushes nothing.

Counters and histograms live in the process and restart with it. The API runs as one worker;
with several workers each would report its own numbers.

| Metric | Type | Labels |
|---|---|---|
| `http_requests_total`, `http_request_duration_seconds` | per route | `handler`, `method`, `status` |
| `llm_call_duration_seconds` | histogram | `provider`, `outcome` |
| `llm_calls_total` | counter | `provider`, `outcome` (`ok`, `rate_limited`, `timeout`, `error`) |
| `llm_tokens_total` | counter | `provider`, `kind` (`prompt`, `completion`) |
| `routing_call_duration_seconds` | histogram | `mode`, `outcome` (`ok`, `no_route`, `timeout`, `error`) |
| `graph_lookup_duration_seconds` | histogram | `provider` (value of `GRAPH_RAG_PROVIDER`), `outcome` |
| `demo_db_pool_size`, `demo_db_pool_in_use`, `demo_db_pool_waiting` | gauge | none |
| `chat_turns_in_flight` | gauge | none |
| `chat_turns_rejected_total` | counter | none |
| `routes_degraded_total` | counter | none |

### GET `/internal/memory-profile`

Staging only, for load tests. Answers 404 unless `MEMORY_PROFILE` is set (`1`, `on`, `true` or
`yes`) and 403 without the `X-Internal` token. With the switch on, the process starts `tracemalloc`
after its warm-up and keeps a baseline snapshot; this route compares the live heap to it.

Response: `traced_bytes`, `rss_bytes` and `top`, the 20 allocation sites that grew most
(`site` as `path:line`, `size_diff_bytes`, `count_diff`). Compare `rss_bytes` with
`traced_bytes`: growth outside the Python heap shows up in the first and not the second. Tracing
slows the process, so numbers taken with it on are for diagnosis, not for capacity.

### Settings

Read at call time. A missing, malformed or out-of-range number falls back to the default with
one `env_setting_invalid` warning.

| Variable | Default | Meaning |
|---|---|---|
| `DEMO_DB_POOL_MAX` | 5 (1 to 50) | Largest number of demo database connections |
| `DEMO_DB_POOL_TIMEOUT_SECONDS` | 5 (1 to 60) | How long a request waits for a free connection |
| `RATE_LIMIT_CHAT_GUEST`, `RATE_LIMIT_CHAT_IP` | 10, 30 | Chat messages per guest and per IP per 10 minutes |
| `RATE_LIMIT_ROUTES_GUEST`, `RATE_LIMIT_ROUTES_IP` | 60, 180 | Route requests per guest and per IP per 10 minutes |
| `LOOKUP_ENABLED` | on | `POST /geocode` and the landing page lookup box; set to false (or 0, no, off) to turn them off |
| `TRUSTED_IP_HEADER` | x-forwarded-for | The one header the rate limiter reads the caller's address from (the right-most `X-Forwarded-For` hop); set `x-real-ip` only if the proxy overwrites it. A client can type any other header |
| `LOOKUP_DAILY_CAP` | 1000 (1 or more) | Geoapify credits the lookup may spend per UTC day |
| `SITUATION_SUMMARY_ENABLED` | off | The cited situation summary on the final triage turn (one extra model call); `true` or `1` turns it on |
| `SUMMARY_TIMEOUT_SECONDS` | 4 (above 0) | How long the summary call may take; a slower call is dropped and the chat is unchanged |
| `LOOKUP_MIN_CONFIDENCE_PERCENT` | 70 (1 to 100) | Lowest Geoapify match confidence a lookup result may have; below it the answer is `not_found` |
| `LOOKUP_BBOX` | `-80.2,43.4,-78.8,44.1` | Lookup area, lng/lat min then max |
| The lookup caller-hash salt | none | Salt for the daily caller hash in `lookup_events`; unset skips recording |
| `RATE_LIMIT_LOOKUP_IP` | 20 | Lookups per IP per 60 s |
| `LLM_TIMEOUT_SECONDS` | 30 (1 to 300) | Timeout of one provider call |
| `LLM_PROVIDER` | `groq` | Single provider: `groq`, `openai` or `anthropic` |
| `LLM_PROVIDER_CHAIN` | unset | Ordered fallback, for example `groq,openai,anthropic`. Wins over `LLM_PROVIDER` |
| `OPENAI_API_KEY`, `OPENAI_MODEL` | none | Required for the `openai` provider. The model has no default |
| `WAIT_CACHE_TTL_SECONDS` | 30 (1 to 900) | How often the API reloads wait-time data into memory (plus up to 20%) |
| `MAP_MIN_MAX_AGE_SECONDS` | 30 (1 to 900) | Smallest `max-age` sent with `/facilities` |
| `LLM_MAX_CONNECTIONS` | 2000 (1 to 20000) | Connections each provider client may hold; caps LLM calls in flight |
| `CHAT_HISTORY_MESSAGES` | 20 (1 to 200) | Messages of a session read from the store for each turn |
| `MAX_TURNS_IN_FLIGHT` | 0 (no limit) | Chat turns in flight per process before the busy answer |
| `ADMISSION_RETRY_SECONDS` | 3 (1 to 60) | `retry_after` of that busy answer, plus 0 to 2 seconds |
| `LOAD_AWARE_ROUTING` | on | `off` recommends the nearest facility for every severity |
| `LOAD_SCORE_TIE_MINUTES` | 5 (0 to 120) | Candidates within this many minutes of the best score are a tie |
| `LOAD_WINDOW_MINUTES` | 15 (1 to 120) | How far back recent recommendations count as load |
| `ROUTES_UP_FRONT` | 1 (1 to 3) | Candidates the web app routes before the guest asks |
| `GEOAPIFY_RATE_PER_SECOND` | 5 (1 to 1000) | Geoapify calls per second per process; the plan's rate divided by the number of processes |
| `MEMORY_PROFILE` | off | Turns on `tracemalloc` and `/internal/memory-profile`. Staging service only |
| `GROQ_BASE_URL`, `GEOAPIFY_BASE_URL` | unset | Point the API at a mock. Staging service only, never in Doppler `stg` |

The rate-limit variables exist for load tests on staging; the public demo keeps the defaults.

### LLM provider fallback

With `LLM_PROVIDER_CHAIN` set, a chat call goes to the first provider and moves to the next one
when the failure belongs to that provider: rate limit (429), timeout, server error (5xx),
connection failure, or rejected credentials (401, 403). Any other error is raised at once. Each
provider is tried once per call, with its SDK retries off. A switch logs `llm_fallback` with
`from_provider`, `to_provider` and `outcome`, and both attempts appear in `llm_calls_total`.

Do not enable a chain for guests before the triage vignette check has run on every model in it:
a different model can classify severity differently.

## Shared Types Reference

Canonical definitions live in `shared/types.ts`. Replicated here for documentation.

```typescript
export type Severity         = "routine" | "moderate" | "urgent" | "emergent";
export type FacilityCategory = "hospital" | "ambulatory" | "residential";

export interface Facility {
  name:                 string;
  category:             FacilityCategory;
  source_facility_type: string;
  accepted_severity:    Severity[];
  address:              string;
  lat:                  number;
  lng:                  number;
  id?:                  string;
  source?:              string;
  created_at?:          string;
  updated_at?:          string;
}

export interface TriageRequest {
  message: string;
  lat:     number;
  lng:     number;
}

export interface ToolTrace {
  tool:        string;
  status:      "pending" | "done" | "error";
  durationMs?: number;
}

export interface TriageResult {
  severity:      Severity;
  reasoning:     string;
  facility:      Facility;
  travelMinutes: number;
  distanceKm:    number;
  toolTrace:     ToolTrace[];
}
```

---

## LLM Tool Definitions

The backend passes the following tools to the LLM client. Tool schemas are defined in `backend/llm/tools.py`.

### `classify_severity`
Used in parallel step (Tool 1a).

```json
{
  "name": "classify_severity",
  "description": "Classify the severity of a patient's symptoms into one of four triage levels.",
  "input_schema": {
    "type": "object",
    "properties": {
      "severity": {
        "type": "string",
        "enum": ["routine", "moderate", "urgent", "emergent"]
      },
      "reasoning": {
        "type": "string",
        "description": "Plain-language explanation of the classification for the patient"
      },
      "symptoms": {
        "type": "array",
        "items": { "type": "string" },
        "description": "List of up to 5 discrete symptoms extracted from the message"
      }
    },
    "required": ["severity", "reasoning", "symptoms"]
  }
}
```

### `get_nearest_facility`
Used in chained step (Tool 2) — called after severity is known.

```json
{
  "name": "get_nearest_facility",
  "description": "Given a severity level and user location, return the nearest appropriate facility and routing information.",
  "input_schema": {
    "type": "object",
    "properties": {
      "severity": { "type": "string", "enum": ["routine", "moderate", "urgent", "emergent"] },
      "userLat": { "type": "number" },
      "userLng": { "type": "number" }
    },
    "required": ["severity", "userLat", "userLng"]
  }
}
```

This tool is implemented server-side: when the LLM calls it, the backend executes the Geoapify RouteMatrix call and returns the result — the LLM does not call Geoapify directly.

---

## Geoapify Integration

**Endpoint:** `POST https://api.geoapify.com/v1/routematrix`  
**Called by:** Backend only (never frontend)  
**Auth:** `GEOAPIFY_API_KEY` env var injected via Doppler, used by the backend only. There is no browser key.
**Mode:** `drive`  
**Sources:** `[{ lat: userLat, lon: userLng }]`  
**Targets:** All facilities whose `acceptedSeverity` includes the classified severity level

Response matrix is sorted by `time` ascending. The first result is selected as the recommended facility.

---

## Future Endpoints (Phase 2 — not yet implemented)

| Endpoint | Purpose |
|---|---|
| `POST /session` | Create a persistent session (requires Supabase) |
| `POST /alert` | User-initiated emergency contact notification |
| `GET /facilities` | Return the full facility dataset (implemented in Phase 1, busyness field deferred) |