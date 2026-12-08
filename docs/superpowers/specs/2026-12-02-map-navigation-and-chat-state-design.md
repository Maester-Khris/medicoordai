# C0: map navigation and per-chat state (design)

Date: 2026-12-02. Sprint 26, item 3. Status: design only. Drafted by Gemini Neon High, reviewed and edited by Claude (section 4 rewritten, state and flag decisions changed; see Review notes). No code or tests in this task. Interacts with sibling spec `docs/superpowers/specs/2026-12-02-agentic-sufficiency-design.md` (A4).

## Intent
Today the map is controlled only by clicking filter chips, dropdowns, and pins. Every filter (`categoryFilter`, `openNow`, `open24h`, `openWeekends`, `waitTime`, `proximity`, `nearestMode`, `nearestLimit`, `manualPin`) lives in local React state inside `webapp/src/components/map/MapPanel.tsx` (`useAnchor.ts`, `useProximitySearch.ts`). Facility data is fetched once from `GET /facilities` (`webapp/src/hooks/useFacilities.ts`) and cached in backend memory (`backend/main.py`). On desktop (`webapp/src/Menucomponents/Home.tsx`, `ChatPanel.tsx`), `useConversations` caches sessions and messages (`GET /chat/sessions`), while `useTriageState` holds one global triage result and route cache. Switching chats calls `triageReset` (`Home.tsx:163`), wiping the triage card, drawn route, summaries, and pending buttons. `MapFitBounds.tsx` resets the map view to CN Tower whenever `activeTriage.active` turns false. On mobile (`webapp/src/components/mobile/MobileLayout.tsx`), there is no past-conversations switcher yet, and `FacilityMarkerLayer.tsx` renders `L.divIcon` markers (`icons.ts`) without accessible names. On the backend, `POST /chat/message` (`backend/routers/chat.py`) runs `LLMAgent.respond` (`backend/services/llm_agent.py`) with `find_red_flags` (`backend/services/red_flags.py`, shadow-only today), `POST /geocode` resolves addresses, and `POST /routes` routes by facility id only.

Goal: let visitors navigate and explore the map by typed text through one validated model call with one-click undo, route health concerns safely without clinical claims, and keep one per-chat state so switching chats restores each result.

## Goals
1. Navigate and explore the map from typed text using one model call that returns facility ids, typed numbers within validated ranges, and closed enums only.
2. Validate every plan in pure client code (atomic reject on any failure) before touching the map.
3. Support one-click undo that reverts an entire plan atomically, plus safe cancellation when a second request arrives mid-flight.
4. Handle health-sounding map queries in code: always show the 911 line, show 911 and nearby hospitals on a red-flag match while skipping the planner, and offer symptom chat plus normal controls on other health requests or failures.
5. Share one per-chat state object across triage, map navigation and undo, so switching chats restores each chat's state without leaking coordinates, addresses, or chat text into URLs or logs.

## Non-goals
- Ranked walk-in clinics by wait time, map comparison, or other extra map actions (first to cut per `CHANGELOG.md`).
- Landscape layouts and sheet coverage (M-024, M-025).
- Place-type subtypes: a `subtype` derived from the source facility type, an alias table (stdlib `difflib` with a defined guard), the three outcomes (matched, known kind the data lacks, unknown) and any enrichment of the source data. Sprint 26 only refuses walk-in and clinic requests honestly and renames the labels (the data has no walk-in type); the subtype groundwork is Sprint 27 and the rest later. Recorded 2026-12-05, not built here.
- Multi-step loop agent, security gate (separate Sprint 26 item 5 spec), or any change to triage severity (`routine | moderate | urgent | emergent`).
- New npm packages, new Python dependencies, accounts, or Supabase work/tables (guest demo via `X-Guest-Id`).
- Any clinical safety claim; no clinician has reviewed `RED_FLAG_PATTERNS`.

## Anti-goals
- Partial execution: applying step 1 of a 3-step plan when step 3 has an invalid id or enum.
- Model-controlled safety or coordinates: letting the model invent `lat`/`lng`, URLs, executable text, or decide whether to show 911.
- Chat state bleed: switching from chat A to chat B and seeing chat A's route, filters, or in-flight route response overwrite chat B.
- Privacy regression: putting typed queries, addresses, or coordinates into URLs, `localStorage`, or server/Sentry logs.

## Approaches

### Plan call
| Option | How | Trade-off |
|---|---|---|
| **A. Dedicated `POST /map/plan` with one guarded LLM tool call (proposed)** | Separate FastAPI router reuses `get_llm_client()`, `admission`, `rate_limit`, and `find_red_flags`; passes compact cached facility index `(id, name, category)` to one tool-forced call | Clean separation from triage history/tokens; zero risk of polluting chat sessions or triage prompts; one new route + types in `shared/types.ts` |
| B. Reuse `POST /chat/message` | Add a map-plan tool to `LLMAgent` | Mixes map browse queries into stored 30-day symptom sessions and token caps; risks triage regressions |
| C. Client-side rules only | Regex/keyword parser in `webapp/` | Zero LLM cost, but brittle on natural phrasing for facility names and combined filters |

### Per-chat state storage
| Option | How | Trade-off |
|---|---|---|
| **A. In-memory frontend map keyed by `sessionId` (proposed)** | `useChatStateStore` hook in `AppInner` holds `Record<string, ChatSessionState>` in React state/ref | Instant switch, zero DB migrations, zero PII on disk; dropped on full page reload (chat text still reloads from `GET /chat/sessions`) |
| B. Browser `sessionStorage` | Serialise per-chat state to `sessionStorage` | Survives refresh in one tab, but writes coordinates and summary quotes to browser storage on shared devices |
| C. Backend Postgres JSONB column | Persist UI view/triage snapshot per session | Survives reload across tabs, but adds migrations, 30-day coordinate/PII storage, and backend write traffic on every filter click |

## Design

### Flag and mobile prerequisites
- **Flag:** `MAP_NAV_MODE = off | shadow | enforce` (default `off`; follows `red_flag_floor_mode` in `backend/services/llm_agent.py`, `backend/config.py`). Exposed as `map_nav_mode` on `GET /config` (`AppConfig` in `shared/types.ts`; default `"off"` in `webapp/src/lib/config.ts`).
  - `off`: today's UI unchanged; `POST /map/plan` returns `404` (`{"code":"disabled"}`), matching `POST /geocode`.
  - `shadow`: guest UI unchanged; internal/eval callers can invoke `POST /map/plan`, which runs code checks + planner + validation, logs closed-enum outcomes only, and never mutates the map.
  - `enforce`: enables typed map navigation, Undo, and per-chat restore.
- **Mobile items:** M-015 (name facility markers) is required so planned focus/selection is accessible and testable: add `alt`/`title` (and `aria-label` on `L.divIcon`) in `FacilityMarkerLayer.tsx` / `icons.ts` using facility name or `"N places at this location"`. M-017 (severity labels; currently `SEVERITY_LABEL` in `webapp/src/lib/severityLabels.ts` renders `ROUTINE | MODERATE | URGENT | EMERGENT`) stays an open owner decision. M-024/M-025 are out of scope.

### 1. Plan schema
**Plan-and-run, widened (decided 2026-12-02).** One model call (`POST /map/plan`) returns a single tool call (`emit_map_plan`) with at most `MAX_PLAN_STEPS = 5` steps. It is not an agent loop: the model never sees a step's result (that is Sprint 27). The model receives the user's query and a compact facility index (`id`, `name`, `category`, `address` from `cache.get_cached_facilities()`; address is added so "on King Street West" can match, token cost to be measured by the builder). It returns **facility ids, typed numbers within validated ranges, and closed enums only**: never `lat`/`lng`, URLs, SQL or filter expressions, or free text that code renders or executes. The model writes no answer text; code renders it (Section 3). Wait-time ranking is not an action. Any unknown `action` fails validation and rejects the whole plan.

Steps are of three kinds, all closed:
- **Map state** (change what the user sees, through React state, never DOM access): `set_category`, `set_hours`, `set_proximity`, `clear_filters`, `focus_facility`, `emphasize`, `center_view`.
- **Read** (code searches the facilities the page already holds, nothing leaves the browser): `search_facilities`. These are the Sprint 26 shared search tools; the Sprint 27 loop reuses them unchanged, so there is one definition.
- **References:** a later step may point at the search result with `"first_result"` or `"all_results"` instead of an id. The model chooses the reference, code fills in the ids. This is a pre-planned dependency, not adaptation.

Interfaces to add to `shared/types.ts` first:
```ts
export type MapNavMode        = "off" | "shadow" | "enforce"
export type MapCategoryFilter = "all" | FacilityCategory
export type HoursFilterKey    = "open_now" | "open_24h" | "open_weekends"
export type MapCenterTarget   = "user" | "anchor" | "downtown" | "fit_results"
export type MapOrigin         = "user" | "anchor"          // anchor = a geocoded @location chip, opaque to the model
export type ResultRef         = "first_result" | "all_results"

export const MAX_RADIUS_KM = 50  // radius_km is an integer 1..50; null = no limit

export type MapNavStep =
  | { action: "set_category";     category: MapCategoryFilter }
  | { action: "set_hours";        filter: HoursFilterKey; enabled: boolean }
  | { action: "set_proximity";    radius_km: number | null }
  | { action: "clear_filters" }
  | { action: "focus_facility";   target: string | ResultRef }   // id, or first_result; opens the popup, selects it
  | { action: "emphasize";        targets: string[] | ResultRef } // ids (max 10) or all_results; highlights markers, popups unchanged
  | { action: "center_view";      target: MapCenterTarget }
  | { action: "search_facilities"; category: MapCategoryFilter; open_now: boolean;
      origin: MapOrigin; radius_km: number; sort: "distance"; limit: number } // limit integer 1..10

export interface MapNavPlan { steps: MapNavStep[] } // max 5 steps

export interface MapNavRequest {
  query:   string
  anchor?: { lat: number; lng: number } | null // request body only, never URL
}

export type MapNavOutcome = "plan" | "red_flag" | "empty" | "unavailable"  // server answer

export interface MapNavResponse {
  outcome:          MapNavOutcome
  plan:             MapNavPlan | null
  nearby_hospitals: FacilityCandidate[] // populated on red_flag only
}

// Client-side named end states of running a validated plan (Sprint 27 loop reuses the names)
export type MapRunEnd = "applied" | "no_match" | "rejected"

export interface MapAlternative {   // built by code, never by the model
  label:  string      // fixed template, e.g. "Widen to 25 km", "Show hospitals instead"
  plan:   MapNavPlan  // re-validated before it runs, same Undo
}
```
`emphasize` and `focus_facility` set `highlightedIds` and `selectedFacilityId` in `MapViewState`; marker components read them to draw a stronger ring and, when several popups could show, the focused one is bolded and on top. The model cannot call component or DOM code.

### 2. Validator
Pure module `webapp/src/lib/mapNavValidator.ts` (no React, Leaflet, or network imports): `validateMapPlan(plan: unknown, facilities: readonly Facility[], origins: { hasUserCoords: boolean; hasAnchor: boolean })` returns `{ ok: true; plan: MapNavPlan } | { ok: false; reason: ValidationFailureReason }`. The backend also validates ids and enums before responding, but the client validator is authoritative against the page's loaded `facilities`. **Atomic rule:** any single failure rejects the whole plan (zero steps applied). On rejection the map does not change; the user sees a fixed notice ("Could not update the map from that request"), an "Ask in symptom chat" button, the normal map controls, and the 911 line.

| # | Rule | Failure reason |
|---|---|---|
| 1 | `plan` is a plain object with array `steps` | `invalid_shape` |
| 2 | `steps.length >= 1` (0 steps is "empty", not executed) | `empty_plan` |
| 3 | `steps.length <= 5` | `too_many_steps` |
| 4 | Every `step.action` is one of the 8 closed literals above | `unknown_action` |
| 5 | Every step has only the exact keys for its action (rejects `lat`, `lng`, `url`, `text`, ...) | `extra_fields` |
| 6 | `category` in `all \| hospital \| ambulatory \| residential` (set_category, search_facilities) | `invalid_enum` |
| 7 | `set_hours.filter` in the 3 keys and `enabled` is boolean | `invalid_enum` |
| 8 | `radius_km` is an integer 1..50 (`set_proximity` also allows `null`) | `out_of_range` |
| 9 | `search_facilities.limit` is an integer 1..10, `sort === "distance"`, `open_now` boolean | `out_of_range` |
| 10 | `search_facilities.origin === "user"` needs `hasUserCoords`; `"anchor"` needs `hasAnchor` | `missing_origin` |
| 11 | A string `focus_facility.target`, or any id in `emphasize.targets`, matches a loaded `f.id`; `emphasize.targets` has at most 10 ids | `unknown_facility_id` |
| 12 | `first_result` / `all_results` appear only after a `search_facilities` step; at most one search step | `bad_reference` |
| 13 | `center_view.target` in the 4 values; `"user"` needs `hasUserCoords`, `"anchor"` needs `hasAnchor` | `invalid_enum` / `missing_origin` |
| 14 | `clear_filters` cannot follow another filter step; no two steps set the same single-valued action or the same `set_hours.filter` | `conflicting_steps` |

### 3. Executor, answer, empty result and undo
- **Execution:** a pure function `runMapPlan(current: MapViewState, plan: MapNavPlan, facilities: readonly Facility[], origins)` folds all steps into one next `MapViewState` plus a `MapRunResult { end: MapRunEnd; results: Facility[]; alternatives: MapAlternative[] }`, in one React commit (never step-by-step renders). `search_facilities` filters the loaded facilities by category, open state and distance from the chosen origin (existing proximity logic), sorted by distance, never by wait. A thin Leaflet effect in `MapPanel` applies viewport commands (`focus_facility` reuses the `HighlightRequest` fly-to and popup open; `center_view` takes coordinates only from client state: `geo.coords`, the anchor, `config.downtown_fallback`, or result bounds; respects `prefers-reduced-motion` as in `MapPanel.tsx:948`). `MapFitBounds.tsx` is scoped to triage activation so it does not snap back to CN Tower when a plan runs.
- **Answer text (code, fixed templates):** `renderMapAnswer(result)` writes one or two sentences from the result: count, nearest name and distance, the origin used. A field the record lacks (hours, wait) is written as "unknown", never guessed. A wait figure is shown only with its age and source and never used to order anything. The model supplies ids only, so it cannot state a fact the data does not hold.
- **Empty result (named end state `no_match`, human handoff):** if a search returns nothing, the map is not moved to an empty view. Code builds up to 3 `MapAlternative` chips from the data: the next wider radius that has results (10 -> 25 -> 50), and "Show hospitals instead" with the nearest ones. The text says what was found and what was not. Tapping a chip re-validates and runs its plan, with its own Undo. No second model call. This previews the Sprint 27 "ask then continue" state without a loop.
- **Snapshot and undo:** immediately before applying a validated plan, snapshot `MapViewSnapshot` (all `MapViewState` fields, including `highlightedIds`, `center`, `zoom`). **Undo** restores the whole snapshot in one step and clears it: one undo reverts one plan, not one step. A new validated plan or a tapped alternative overwrites it; manual filter edits clear it. The applied plan is shown as removable chips with one Undo button (UI base).
- **Concurrent requests:** an incrementing `requestId` ref plus `AbortController` (same pattern as `useTriageState.ts:36`). A second typed request aborts the first; a late response with a stale `requestId` is dropped. The snapshot is taken right before applying a validated plan, so aborted or rejected requests never overwrite the previous undo.

### 4. Health path
**Not medical advice; no clinician has reviewed `RED_FLAG_PATTERNS` (`backend/services/red_flags.py`).** Code decides every row; the model never decides what safety content shows. The 911 line (`EmergencyCall` / `SAFETY_LINE`) is static page content and shows on every path, including when the backend is unreachable. Detection reuses `find_red_flags([query])` and no second list.

| Input | Decided by | Shown | Model called? | Map changes? |
|---|---|---|---|---|
| Red-flag match | backend, on the raw query, before any model call | Call 911 prominent, nearby hospitals (`find_nearest_facilities(..., severity="emergent")` with the anchor; the client's already-loaded hospitals nearest the user or downtown if no anchor), offer to open symptom chat | No | Only to show the hospitals, as a normal result with Undo |
| Backend unreachable, 5xx, 429 or timeout | client | 911 line, plain notice, offer to open symptom chat, normal controls | n/a | No |
| Model output fails the validator, malformed output, or empty plan | code | 911 line, "Couldn't update the map from that" notice, offer symptom chat, normal controls | Yes | No |
| Valid plan | code | Updated map, Undo, normal controls, 911 line | Yes | Yes (atomic) |

- **Health concerns that do not match a red flag:** the planner prompt tells the model to return an empty plan for a health or symptom request, so it lands in the "empty" row (chat offered, map unchanged). No keyword list of symptoms is added in v1 (Neon's proposed list rejected: it would be a second, unreviewed health list next to the red-flag one). Limit: a symptom request the model plans as a map action will move the map; the 911 line is still visible and the chat is one tap away. Test the path with the five health sentences the security gate (E1) will also use.
- **Red-flag enforcement is separate from the chat floor mode:** the map path always enforces its red-flag row when `MAP_NAV_MODE` is `enforce`, whatever `RED_FLAG_FLOOR_MODE` says (that setting governs chat replies only). In `shadow`, the match is logged and nothing is shown.
- **Switching to chat** is an explicit tap that opens chat with the typed text prefilled; it never sends automatically.
- **Timeouts:** 6 s backend, 8 s client, as a starting guess to tune; marked as a guess.

### 5. Per-chat state
One `ChatSessionState` object per `sessionId` (plus `"draft"` before `createSession` returns) lives in memory in a new frontend hook `useChatStateStore` mounted in `webapp/src/App.tsx` (`AppInner`) and passed to `Home` and `MobileLayout`:
```ts
export interface MapViewState {
  categoryFilter:     MapCategoryFilter
  openNow:            boolean
  open24h:            boolean
  openWeekends:       boolean
  waitTime:           string
  radius_km:          number | null
  highlightedIds:     string[]
  nearestMode:        boolean
  nearestLimit:       number
  manualPin:          { lat: number; lng: number } | null
  selectedFacilityId: string | null
  center:             [number, number] | null
  zoom:               number | null
}

export type MapViewSnapshot = MapViewState

export interface ChatSessionState {
  triage:          TriageUIState
  mapView:         MapViewState
  undoSnapshot:    MapViewSnapshot | null
  summaries:       Record<string, SituationSummary>
  pendingQuestion: { question: AnswerQuestion; messageId: string; label: string } | null
}
```
- **Switch save/restore:** On `handleSelectSession(nextId)` in `ChatPanel.tsx`, save the active chat's live Leaflet `center`/`zoom` into `store[currentId].mapView`, set `activeSessionId = nextId`, and bind `triage`, `mapView`, `undoSnapshot`, `summaries`, and `pendingQuestion` from `store[nextId]` (or clean defaults if unseen in this tab). When `createSession` returns a new id, promote `"draft"` state into `store[newId]`.
- **Privacy and retention:** Holds `userCoords`, `manualPin`, `triage` (severity/facilities/routes), and `summaries` (patient quotes) **in browser memory only** until tab close or page reload. Nothing is written to URLs, `localStorage`, `sessionStorage`, or logs (`sentryScrub.ts` continues scrubbing coordinates). Existing landing-page `lookupUrl` (`Home.tsx:64`) is untouched here; map navigation and chat-restore never put coordinates, addresses, or chat text in URLs or logs.
- **Dropped on reload:** All `ChatSessionState` fields (`triage`, drawn routes, map filters/pin/viewport, `undoSnapshot`, `summaries`, `pendingQuestion`). Message history still reloads from `GET /chat/sessions` (30-day guest retention in `backend/services/guest_store.py:18`).
- **Migration from today's hooks:** `useConversations` remains the message/session network cache. `useTriageState` becomes session-addressed inside `useChatStateStore` (its `requestRef` + route cache are keyed per `sessionId` so late `/routes` responses update their own chat slot, never the newly selected chat). `MapPanel` accepts controlled `mapView` + `onMapViewChange` props (with uncontrolled fallback when flag is `off`). `Home.tsx` replaces `onSwitchConversation={triageReset}` with `onSwitchConversation={switchSession}`. `MobileLayout.tsx` uses the same store for its active session and `New conversation`.

## Test plan (offline, no network or live LLM)
1. **Plan schema:** TypeScript strict compile checks `shared/types.ts` (zero `any`); backend Pydantic validation rejects unknown actions, extra fields, >5 steps, and unknown facility ids.
2. **Validator:** Unit tests in Vitest covering every row (#1–#14) of the validator table, asserting atomic rejection (zero state changes) and rejection UI copy.
3. **Executor, answer and undo:** Unit tests for `runMapPlan` (multi-step fold, search then `first_result`, `emphasize`, `clear_filters`, `center_view`, `radius_km` 5 and 1), `renderMapAnswer` (unknown fields say "unknown", no wait ordering), the `no_match` end state (alternatives built, each re-validated, map unmoved, tap runs with Undo), single-click Undo restoring the full `MapViewSnapshot`, manual edit clearing Undo, and superseded second request aborting the first without corrupting `undoSnapshot`.
4. **Health path:** Backend unit tests with a fake LLM client verifying every row of the table: a `find_red_flags` hit skips the LLM and returns hospitals; timeout, 500, 429, malformed output and empty plan each keep the 911 line, offer chat and leave the map unchanged; the five health sentences give an empty plan or a red-flag row with a fake model that mimics the prompt; the 911 line is present in every row.
5. **Per-chat state:** React hook/component tests switching between two chats with distinct triage results, selected facilities, map filters, and undo snapshots; in-flight route for chat A finishing after switching to chat B updates chat A only; reload resets store while messages load from `useConversations`; URL and logs contain no coordinates, addresses, or query text.

## Limits and risks
- **Unreviewed red-flag list:** `RED_FLAG_PATTERNS` has no clinical sign-off; false negatives on non-listed emergency wording are possible (same known gap as `CHANGELOG.md` Sprint 24).
- **Non-red-flag health requests rely on the planner prompt:** a model that plans a map action for a symptom request moves the map; mitigated by the always-visible 911 line and one-tap chat, measured by the five health sentences.
- **Provider tool-call reliability:** As noted in A4, some providers ignore optional tools; forcing `emit_map_plan` on `POST /map/plan` reduces misses, and failures fall back safely to normal controls + chat offer.
- **MapPanel re-render cost:** Lifting filter state out of `MapPanel` must preserve `memo` and avoid rebuilding 300 marker icons on unrelated chat keystrokes (`MapPanel.tsx:63`).
- **Reload loss:** Refreshing the tab loses triage cards and map filters; accepted trade-off to avoid persisting coordinates/quotes in browser storage or new DB tables.
- **`/facilities/nearby` URL coordinates:** `useProximitySearch.ts:45` currently puts `lat`/`lng` in query params; Sprint 26 item 2 moves coordinates to request bodies.

## What is left to the builder
Exact planner system prompt and compact facility-index formatting; exact rate-limit bucket numbers for `POST /map/plan` in `backend/services/rate_limit.py`; exact UI layout of the map-nav input, status banner, and Undo button on desktop and mobile; exact `MapPanel` controlled/uncontrolled prop wiring; exact Playwright end-to-end specs (including M-015 accessible marker checks).

## UI base (mockups, so later sprints do not start blank)
Shared base for map navigation (this sprint) and the harness-engineering "agent run" view (later sprint): the map, the filter chips, the Call 911 button, and a slim terminal-style input bar docked at the bottom. Mockups (Gemini, not code; copies outside the repo, originals in `artifacts/2026-12-01-care-shortlist-mockups/`): `/home/niki/Documents/rx-next/interview-prep/images/medicoord-sprint-26-27/agentic-map-navigation/` and `.../harness-engineering/`.
- **Input bar with mention chips.** `@facilities` targets the map filters ("show hospitals and walk-in clinics open 24/7 within 3 km"). `@<facility name>` targets one facility ("@A compare with @B"). The chip is picked by the user from the data the page holds, so the model never invents the id.
- **Place lookup chip (decided 2026-12-02).** An `@location` (geocode) chip sends its text to the existing `/geocode` path (`webapp/src/lib/geocode.ts`, rate-limited) and code, not the model, receives the coordinates. The plan only gets an opaque anchor id, so no coordinates or addresses come from the model and none go in a URL. This replaces the closed neighbourhood list.
- **Visible, undoable actions.** The applied plan shows as removable chips ("Filter: Residential x", "Dist: 1 km x", "Fly to results x") and one Undo button. This is the Section 3 undo surface.
- **Emergency bypass.** Typing "I have chest pain" shows a red "EMERGENCY BYPASS: CALL 911 IMMEDIATELY" strip and the nearest hospitals; the agent is skipped. This is the Section 4 red-flag row.
- **One-sentence answer and trust.** A short result card with distance, open state and wait; optional "Why this pick" and "wait updated N min ago, source" lines. Wait lines must come from fields the page holds. The brief says no ranked walk-in by wait, so the "shortest wait" example in the mockup is **not** built.
- **How the model moves the map.** The six `MapNavStep` actions are the map tools: `set_category`, `set_hours`, `set_proximity`, `clear_filters`, `focus_facility`, `center_view`. The model chooses and orders them; code validates the whole plan and runs it through one reducer (Section 3). The model never calls the map directly and never gets a live handle on it. A later loop agent (Sprint 27, out of scope) would call the same actions one at a time with the harness limits shown in the mockups.
- **Radius (decided 2026-12-02):** `radius_km` is a typed input (integer 1 to 50), so 1 km, 3 km and 5 km work. The existing distance dropdown must show a custom value ("Dist: 5 km"); the builder wires that. The old `ProximityRadius` preset type is replaced.
- **Relation to Sprint 27 (decided 2026-12-02).** This sprint is plan-and-run: the baseline "one call plus fixed script". The Sprint 27 loop (step, time and cost limits, named end states, a question that can resume) is built for the care-home shortlist goal; its loop mechanics are general, its four behaviours (ask then continue, retry then report, stop at firm limits, change direction) are written for that goal. To let map navigation reuse them later without a rewrite, this spec keeps one search/details tool definition and names the end states (`applied`, `no_match`, `rejected`). It does not promise the behaviours come free.
- **Design rule (owner, 2026-12-02):** UI design and implementation from now on follow the brainstorm mockups above.
- **Facility compare (mockup 5):** first to cut, out of scope here.
- **Harness views (later):** a side panel "Agent run" with steps labelled MODEL DECIDES or FIXED CODE, a retry budget, a "Still unknown" box. Not built here; Section 3's step list and plan result should stay serialisable so that panel can read them.
- Mockup text is illustrative (typos, invented waits). Treat layout as the reference, not the copy.

## Open decisions for the owner
1. **M-017 severity labels (decided 2026-12-02):** the four schema words `ROUTINE | MODERATE | URGENT | EMERGENT` on web and mobile, no ESI numbers, one shared map in `lib/severityLabels.ts`. Open check for the builder: confirm no screen still shows `NON-URGENT` or ESI text.
2. **Plan call (decided 2026-12-02):** dedicated `POST /map/plan`.
3. **Per-chat state (decided 2026-12-02):** in browser memory for guests. When login and profiles return, the state moves to Postgres. Keep the `ChatSessionState` shape serialisable and free of coordinates and chat text beyond what the page already holds.
4. **Place text (decided 2026-12-02):** the `@location` chip via existing `/geocode`; no neighbourhood enum.
5. **Chat-restore flag (confirmed 2026-12-02):** `CHAT_RESTORE_MODE = off | enforce`, default off. It is separate because the cut order drops chat-restore before map navigation, and because it changes existing behaviour (switching chats), while map navigation is new behaviour. `off` keeps today's switch (the triage result is lost). `enforce` saves the per-chat state on switch and restores it. No `shadow`, since there is nothing to compare silently.
6. **Timeouts:** 6 s backend and 8 s client are guesses; measure in the shadow run.

## Review notes (Claude, 2026-12-02)
- Cited paths and lines were checked against the repo (`Home.tsx:163`, `MapPanel.tsx:948`, `useTriageState.ts:36`, `guest_store.py:18`, `/geocode` 404 pattern, `useProximitySearch.ts` query-string coordinates): all hold. Files the draft called unverified exist.
- Changed: section 4 rewritten (no keyword list, backend-unreachable row, enforcement independent of the chat floor mode); `knownFacts` removed from per-chat state because the A4 design is stateless; `health_redirect` outcome removed; chat-restore gets its own flag.
- Not checked: the planner prompt, rate-limit numbers, and the `MapPanel` controlled-prop refactor cost (builder items).

## Addendum (2026-12-04 to 2026-12-05): changes after the browser check

What the build does beyond the design above. Each change has tests; the commits are on the Sprint 26 branch.

**Backend (`backend/services/map_plan.py`, `POST /map/plan`)**
- **Real GPS only.** The request carries `has_user_coords`. The model may use the `user` origin or target only when it is true, and the validator rejects a plan that uses `user` without it. (8dc553a)
- **Null search values repaired at the boundary.** `_fill_search_defaults` turns a `null` `radius_km` into 10 km and a `null` `limit` into 5 before `parse_plan`; `parse_plan` itself stays strict (rule 8). (8dc553a)
- **Code-owned refusals before any model call**, returned as `outcome: "empty"` with a `reason`:
  - `unsupported_place`: pharmacies, drug stores, dentists, optometrists and opticians, physiotherapy (none are in the data). (8dc553a)
  - `kind_not_in_data`: walk-in, walking clinic, urgent care and bare "clinic" requests with no named candidate, because the data has no walk-in type. (a7fe2aa, c20f090)
  - `reason` is null for every other outcome.
- **Rule 3 of the planner prompt reworded** so place searches are not treated as clinical advice. (5b5d381)
- The red-flag path is unchanged. With no anchor, its hospitals are measured from downtown Toronto.

**Web app (`useMapNav`, `mapNavRun`, map bar)**
- **Downtown fallback.** With no GPS and no `@location`, downtown Toronto stands in as the anchor so proximity searches still work, and the answer names it ("downtown Toronto"). (7e67b55)
- **Map matches the answer.** A search step also sets the radius, open-now and category on the map, even when the plan has no separate filter step. The answer names the nearest facility. Undo, or a manual filter change, clears the answer. (7e67b55)
- **Nearest result highlighted**, and a shorter placeholder in the map bar. (9754ff7)
- **Bar placement.** On desktop the bar sits to the right of the legend. On phones the legend hides while the bar shows. The controls stay in one row and the card scrolls. (e71d59f, 9a275ba)
- **Badge and pin.** The badge counts the places actually drawn under every filter. The search pin has a name (`title`). (d9a58c8)
- **New conversation** discards the unsent bar draft and its map state, on desktop and phone. (534b0b1, 57bf7cc, 8b35303, 9b7b621)
- **Honest refusal text per reason**, and the `ambulatory` category shown as "Community care" in the legend, chips, summary and applied chip. (3ae9450, 9fd6352)

**Still open:** whether the search pin needs an `aria-label` as well as its `title`; whether New conversation should also clear the bar's place box (today only the main text is cleared); the place-type subtypes (Sprint 27, G2). The production setting of `MAP_NAV_MODE` and `CHAT_RESTORE_MODE` is recorded in the changelog.
