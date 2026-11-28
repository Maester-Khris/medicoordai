# T4 Feedback and Funnel Events Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: superpowers:executing-plans. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Measure the sprint metric (started chat or lookup that reaches a facility plus a directions or 911 tap), and give the comment box a privacy note.

**Architecture:** Three new event types on the existing `events` table and `POST /events`. The existing guest id identifies lookup visitors; their rows have no `session_id`. Start, recommendation and thumbs are already stored, so nothing new is recorded for them.

**Tech Stack:** FastAPI, Pydantic, Alembic on Postgres, React 18 with strict TypeScript. No new dependencies.

**Spec:** Sprint 25 item 4 in `CHANGELOG.md`; owner decisions of 2026-11-28 below.

## Owner decisions (2026-11-28)
1. Lookup tracking uses the guest id. No new lookup session id.
2. Desktop gets a Google Maps directions link in popups and an always-visible 911 button on the map.
3. The comment box appears after either thumb. A thumb stays required.

## Global Constraints
- Events carry no address, coordinates, facility id or message text.
- Event names: `lookup_shown`, `directions_tapped`, `call_911_tapped`.
- `duration_ms`: whole number, 0 to 120000.
- Events are sent only in demo mode, never throw, and never delay opening Maps or the 911 panel.
- `shared/types.ts` changes before the backend route model. TypeScript strict, no `any`.
- Do not touch `CHANGELOG.md`, `backend/scripts/slot_accept.py` or `slot_spike.py`.
- Each commit needs owner approval: one-line conventional message, no attribution lines, no push.

## Commits (three for the whole plan)

| # | Contents | Message |
|---|---|---|
| 1 | Task 1, the query from Task 6, this plan | `feat: add lookup and tap funnel events to the API with a funnel report query` |
| 2 | Tasks 2, 3 and 5 | `feat: track lookup, directions and 911 events, add desktop directions and 911, and fix mobile list distances` |
| 3 | Task 4 | `feat: invite a comment after either thumb and update the data disclosure` |

Fixes from the browser check go into commit 2 or 3 before it is made. If one needs a commit already made, ask the owner.

## Run order

| Wave | In parallel | Why |
|---|---|---|
| A | Task 1 and Task 4 | no shared files |
| B | Tasks 2, 3, 5 in that order, alongside the Task 6 query | 2, 3 and 5 share `MapPanel`, `guestEvents.ts` or `MobileLayout` and need Task 1's types; the query needs only Task 1 |
| C | Browser check | needs everything |

## Not changed
`record_event`'s `on conflict` clause, the unique index, `FeedbackRequest`, `POST /geocode`, `lookup_events`, triage and LLM code, `ProfilePage.tsx` (its directions button is a placeholder outside the funnel).

## Review Focus
1. **Address changed from the rail while old places are on screen:** no `lookup_shown` until the new address's places render. (Task 3)
2. **Reload or shared lookup link:** no `lookup_shown`, so one lookup is never counted twice. Cost: arrivals by link are not counted. (Task 3)
3. **Switching thumbs after typing a comment:** the comment is kept. Today a thumbs-up sends an empty comment. (Task 4)
4. **Facility with unusable coordinates:** no Maps link and no `directions_tapped`. (Task 2)
5. **Tap after "New conversation":** it is not credited to the old chat session. (Task 2)

Test commands: `W` = `cd webapp && npm run test -- --run && npx tsc -b`. `B` = activate pydev, then from `backend/`: `UPSTASH_REDIS_URL=redis://localhost:1 pytest -q`.

---

### Task 1: Contract, API and migration 0010

**Files:** `shared/types.ts`, `backend/models.py` (`GuestEventRequest`), `backend/routers/demo.py`, `backend/services/guest_store.py` (`record_event`), create `migrations/postgres/versions/20261128_0010_funnel_events.py`, `docs/API.md`. Tests: `backend/tests/test_demo_router.py`, `test_guest_store.py`, create `test_migration_0010.py`.

**Produces:** `GuestEventRequest.session_id?: string`; `type` gains the three names. `record_event(guest_id: str, event_type: str, session_id: str | None, mode: str | None = None, duration_ms: int | None = None) -> bool`.

| type | session_id | duration_ms | mode, element_id |
|---|---|---|---|
| `lookup_shown` | forbidden | required | forbidden |
| `directions_tapped`, `call_911_tapped` | optional | forbidden | forbidden |
| existing three | required, as today | as today | as today |

- [ ] **Step 1: Failing tests**
  - Router: each table row gives 204 when valid and 422 when invalid; no session calls `record_event(GUEST, "lookup_shown", None, None, 900)` with `None`, not the string `"None"`; a tap with an unowned session gives 404; `route_drawn` without a session gives 422.
  - Store: two `directions_tapped` with `None` give two rows; two with the same session give one; an unowned session returns `False`.
  - Migration (copy the recording-op pattern in `test_migration_0008.py`): `0010` revises `0009`; upgrade has no `drop column`, `drop table`, `drop index` or `delete`; downgrade deletes the new-type rows before restoring the old checks.
- [ ] **Step 2:** Run `B`. Expect only the new tests to fail. Store tests need a local throwaway Postgres; if they skip, say so.
- [ ] **Step 3: Implement.** In `record_event`, run the ownership check only when `session_id is not None`. Migration rules:
  - replace `events_type_check` with the 0009 list plus the three types;
  - replace `events_duration_only_on_mode_changed` with `events_duration_only_on_timed_events`: `duration_ms is null or type in ('mode_changed', 'lookup_shown')`;
  - add `events_lookup_shown_fields`: `type <> 'lookup_shown' or (session_id is null and duration_ms is not null)`.
- [ ] **Step 4:** Run `B`, expect all pass. Rehearse upgrade, downgrade, upgrade on a throwaway Postgres.
- [ ] **Step 5:** Add the table to `docs/API.md`. No commit yet: see Commits, number 1.

### Task 2: Directions and 911 taps, desktop link and map button

**Files:** `webapp/src/lib/guestEvents.ts`, `hooks/useNextActions.ts`, `hooks/useTriageState.ts` (and its state type), `components/EmergencyCall.tsx`, `components/triage/TriageCard.tsx`, `components/mobile/BottomSheet.tsx`, `components/mobile/MobileLayout.tsx`, `Menucomponents/subcomponent/ChatPanel.tsx`, `Menucomponents/Home.tsx`, `components/map/MapPanel.tsx`, `components/map/components/FacilityMarkerLayer.tsx`, `UnifiedFacilityPopup.tsx`, and their tests.

**Produces:**
- `postDirectionsTapped(sessionId: string | null): Promise<void>` and `postCallEmergencyTapped(sessionId: string | null): Promise<void>`; a `null` id is left out of the body.
- Triage state gains `sessionId: string | null`, set by `applyTriageResult`, cleared by `reset`.
- `useNextActions(sessionId: string | null)`; `EmergencyCall` gains a **required** `sessionId: string | null`, so `tsc` finds every call site.
- `UnifiedFacilityPopup` gains `lat: number`, `lng: number`, `sessionId: string | null`.

Session source: ChatPanel's header uses `activeSessionId`; BottomSheet gets MobileLayout's `activeSessionId`; TriageCard, popups and the map button use `triage.sessionId`.

- [ ] **Step 1: Failing tests:** both senders send the right body, omit a null session, send nothing outside demo mode; `useNextActions` sends only when Maps opened; `EmergencyCall` sends on tap for touch and desktop, not on Close; the popup shows a "Directions" link with `buildDirectionsUrl`'s href, `target="_blank"`, `rel="noopener noreferrer"`, and no link for bad coordinates; Home shows the map 911 button with the chat collapsed; `reset` clears `sessionId`.
- [ ] **Step 2:** Run `W`, expect the new tests to fail.
- [ ] **Step 3: Implement.** Send from inside `EmergencyCall.reveal` and `useNextActions`, so no call site sends its own event. In `useNextActions`, open Maps first (it must stay inside the user's tap), then send. The popup link is a plain `<a>`. The map button lives in `Home.tsx` inside the map wrapper, bottom left, so it does not depend on the chat; mobile already has one in the sheet.
- [ ] **Step 4:** Run `W`, expect all pass.
- [ ] **Step 5:** No commit yet: see Commits, number 2.

### Task 3: `lookup_shown` with time to result

**Files:** create `webapp/src/lib/lookupTiming.ts` and its test; modify `hooks/useGeocode.ts`, `components/map/MapPanel.tsx`, `lib/guestEvents.ts`, and their tests.

**Produces:**
- `markLookup(lat: number, lng: number, startedAt: number): void`
- `takeLookupDuration(lat: number, lng: number, now?: number): number | null` returns the time once for the marked point (matched with `lookupUrl`, so 4 decimals), otherwise `null`.
- `postLookupShown(durationMs: number): Promise<void>`, rounded and clamped like `postModeChanged`.

- [ ] **Step 1: Failing tests:** no mark gives `null`; a second take gives `null`; another point gives `null` and keeps the mark; rounded and unrounded forms of one point match; a failed geocode marks nothing. MapPanel: no send while loading, with no places, or while the places shown belong to the previous address; one send for the new address.
- [ ] **Step 2:** Run `W`, expect the new tests to fail.
- [ ] **Step 3: Implement.** The mark is a module variable, so a reload clears it. `useGeocode.submit` is the one place both address boxes pass through. MapPanel takes the duration in an effect only when the manual pin equals the lookup anchor, loading is over and places are on screen (desktop `nearest.shown`, mobile `proximityResults`). The time covers address submit to places ready to draw, not map tiles.
- [ ] **Step 4:** Run `W`, expect all pass.
- [ ] **Step 5:** No commit yet: see Commits, number 2.

### Task 4: Comment box and disclosure page

**Files:** `components/triage/FeedbackControl.tsx` (+ test), `pages/DataDisclosurePage.tsx`.

- [ ] **Step 1: Failing tests:** the box and note appear after either thumb and not before; switching thumbs sends the typed comment.
- [ ] **Step 2:** Run `W`, expect failures.
- [ ] **Step 3: Implement.** Placeholder: `Anything else? (optional)`. Note under the box: `Please don't include names, health card numbers or other personal details.` Both thumbs send the current comment.
- [ ] **Step 4: Disclosure page.** In the feedback and events row, list: conversation started, recommendation shown, route drawn, travel mode changed and its timing, follow-up question asked and answer tapped, summary shown and link tapped, address lookup shown and its timing, directions tap, 911 button tap. Say lookup and chat activity share the random browser ID, and no address, location or message text is in these records. Add a lookup row: the typed address goes to Geoapify; our lookup counter stores the outcome and a salted daily hash of the IP, not the address. Before writing it, check what the 30-day geocode cache stores and state that exactly. Update `lastUpdated`.
- [ ] **Step 5:** Run `W`. Commit 3, after commits 1 and 2.

### Task 5: Mobile list measures from the searched address

**Added scope, approved 2026-11-28.** A code read shows `MobileLayout` gives `FacilityList` GPS or downtown as its origin and never the lookup pin, while the map uses the pin. A lookup visitor on a phone would see distances from the wrong place.

**Files:** `components/mobile/MobileLayout.tsx` (+ test).

- [ ] **Step 1: Failing test:** with a lookup URL, the list origin is the searched point even when GPS is available, and it is not marked as the fallback.
- [ ] **Step 2:** Run `W`, expect failure.
- [ ] **Step 3:** Origin order: lookup anchor, then GPS, then downtown.
- [ ] **Step 4:** Run `W`. Commit 2 (Tasks 2, 3 and 5).

### Task 6: Metric query and browser check

**Files:** create `backend/scripts/funnel_report.sql` (read-only, takes a `since` date). Excludes `guests.is_internal`. Days are UTC.

| Number | Definition |
|---|---|
| Chat started | sessions with `session_started` |
| Chat reached | those with `recommendation_shown` and a directions or 911 tap carrying that session |
| Lookup started | distinct (guest, day) with `lookup_shown` |
| Lookup reached | those with a tap that has no session, same guest and day, at or after the first `lookup_shown` |
| Sprint metric | (chat reached + lookup reached) / (chat started + lookup started) |
| Time to result | median `duration_ms` of `lookup_shown` |
| External lookups | count of `lookup_shown`, and distinct guests |
| Thumbs | up and down counts from `feedback`, shown separately |

- [ ] **Step 1:** Seed a local throwaway Postgres with: a reached chat, an unreached chat, a reached lookup guest-day, a tap before any lookup, and an internal guest. Expected: started 3, reached 2.
- [ ] **Step 2:** Run the query and compare.
- [ ] **Step 3: Browser check** on the local stack, desktop and phone widths: 911 visible on lookup arrival with chat collapsed and not covering map controls; its panel readable; the popup link opens Maps (hover popups must be pinned by clicking the marker); one `lookup_shown` per submit and none on reload; comment box usable. Do not call a real geocoding provider.
- [ ] **Step 4:** The query goes in commit 1.

## Limits of the metric
- A lookup that fails or finds nothing is not in the denominator, so the lookup half measures "places shown, then tap". Failures stay visible in `lookup_events`.
- A desktop 911 tap opens a panel; it does not prove a call.
- Clearing browser storage creates a new "person".
- The owner's own test visits count unless the browser carries the internal token.

## Deploy
Migrations 0006 to 0010 go with the backend (0009 must not run ahead of it). Backend before web app, since the old API rejects the new event types. Rolling back the code leaves 0010 harmless; do not downgrade it, as that deletes the new events. Run the nightly gate after T4 lands.

## Skills that shaped this plan
writing-plans and test-driven-development (task shape, tests first); clean-architecture (event rules stay in the request model and database checks); pragmatic-programmer and ponytail (reuse the guest id, table, route and unique index; send from two shared components); clean-code (one sender per action).
