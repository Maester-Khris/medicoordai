# Nearest-first Lookup Results Implementation Plan (S3c)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On desktop, a lookup arrival shows the 3 nearest facilities with open popups (radius 2 -> 5 -> 10 km until at least 3 are found), nearby-based type chip counts, and a pin labelled "Near <label>"; "Show more nearby" returns to today's 10 km view.

**Architecture:** One pure module, `lib/nearestFirst.ts`, holds every decision (selection, widening, counts, label parsing). `MapPanel` composes it over the single existing `/facilities/nearby` response; `FacilityMarkerLayer` gains an optional `openIds` prop; `NearestSummary` is a small presentational component. No backend change.

**Tech Stack:** React 18, TypeScript strict, react-leaflet, react-router-dom (navigation state), vitest (pure functions, jsdom with `act`), Playwright for the browser check.

**Spec:** `docs/superpowers/specs/2026-11-23-nearest-first-lookup-design.md`

**Lenses applied:** brainstorming (approaches and scope fixed in the spec), clean-architecture (pure core, composing shell), pragmatic-programmer (one fetch, no new radius options, label in state not URL), clean-code (small named functions and constants), frontend-design (details visible on arrival, plain summary line, one escape), test-driven-development (tests first, watched failing).

## Global Constraints
- Worktree: `git worktree add -b tmp/agy-s3c /tmp/agy-s3c tmp/agy-s3b`, then `cp -a` the main checkout's `webapp/node_modules`. Never on `main` or `preview`; nothing is pushed; `tmp/agy-lookup` and `tmp/agy-s3b` are not changed or merged.
- TypeScript strict, no `any`, a props interface per component; no new npm package.
- Existing look only: glass panel `rgba(10, 29, 39, 0.82)`, blur 16 px, border `1px solid rgba(28, 70, 89, 0.55)`, mint `#48F6C1`, muted `#7AA0B0`.
- Desktop and lookup arrival only. Mobile (below 1024 px layout) and every other `/app` visit behave as in S3b. No flag, no query parameter, no URL change beyond S3's `?lat&lng`.
- The typed address and the label never go into the URL, storage, logs or analytics.
- Commits: conventional, one logical commit, **needs the user's explicit approval of the message**, no AI attribution, no trailers. Stage only this task's files by name (the main checkout holds another session's uncommitted backend work; it is not ours).
- Local stack only: `make ROOT=/tmp/agy-s3c -o migrate-local -o infra-up local-up`. No real Geoapify key, no deploy, no Supabase.

## Review Focus
- Chips filter in memory while nearest-first is on, so counts do not collapse after a click (Task 1, `useProximitySearch` is called with `all`).
- Failure and empty paths: nearby request error falls back to today's view; zero results shows the "No ... within 10 km" line and a working "Show more nearby".
- Popups: three open at once at 1024 px without covering the pin, chips or legend; hover-out must not close an open one.
- The pin label is plain text and absent from the URL.
- Leaving the mode (Show more, or the visitor placing their own pin) restores S3b behaviour exactly.

---

### Task 1: Nearest-first results, chip counts and labelled pin

**Files:**
- Create: `webapp/src/lib/nearestFirst.ts`, `webapp/src/lib/nearestFirst.test.ts`
- Create: `webapp/src/components/map/components/NearestSummary.tsx`, `webapp/src/components/map/components/NearestSummary.test.tsx`
- Modify: `webapp/src/components/landing/LookupBox.tsx` and `LookupBox.test.tsx` (label in navigation state)
- Modify: `webapp/src/components/map/MapPanel.tsx` (mode, derived lists, summary, labelled pin, fit)
- Modify: `webapp/src/components/map/components/FacilityMarkerLayer.tsx` (optional `openIds`)
- Modify: `webapp/src/components/map/config/icons.ts` (distinct lookup pin icon)

**Interfaces:**
- Consumes: `NearbyFacility` (`shared/types.ts`), `CategoryFilter` (`config/categories`), `useProximitySearch(anchor, proximity, categoryFilter)`, `GeocodeResult.label`.
- Produces in `nearestFirst.ts`:
  - `NEAREST_LIMIT = 3`, `RADIUS_STEPS_M = [2000, 5000, 10000] as const`
  - `selectNearest(results: NearbyFacility[], category: CategoryFilter): { shown: NearbyFacility[]; radiusM: number | null }`
  - `countByCategory(results: NearbyFacility[]): Record<CategoryFilter, number>`
  - `readPinLabel(state: unknown): string | null`
- `NearestSummary` props: `interface NearestSummaryProps { shownCount: number; radiusM: number | null; categoryLabel: string; onShowMore: () => void }`
- `FacilityMarkerLayer` new optional prop `openIds?: ReadonlySet<string>`.

- [ ] **Step 1: Write the failing tests.**
  - `nearestFirst.test.ts`: `selectNearest` cases from the spec (3 within 2 km stays 2 km; 1 within 2 km and 3 within 5 km gives radius 5000 and the 3 nearest; fewer than 3 within 10 km returns all at 10000; none returns `{ shown: [], radiusM: 10000 }`; empty input returns `{ shown: [], radiusM: null }`; unsorted input comes back sorted; category filter applied before counting; equal distances ordered by `facility_id`). `countByCategory` (all / hospital / ambulatory / residential). `readPinLabel`: `{ label: ' Danforth Ave ' }` gives `'Danforth Ave'`; `null`, `undefined`, `{}`, `{ label: '' }`, `{ label: '   ' }`, `{ label: 5 }` give null; a 200-character label is cut to 120.
  - `NearestSummary.test.tsx` (`// @vitest-environment jsdom`, harness as in `CollapsedChatEntry.test.tsx`): 3 shown at 2000 renders "3 nearest within 2 km"; 2 shown at 10000 renders "2 nearest within 10 km"; 0 shown renders "No Hospital places within 10 km" for `categoryLabel="Hospital"`; one real `button` named "Show more nearby", enabled, not negative `tabIndex`, click calls `onShowMore` once.
  - `LookupBox.test.tsx`: extend the existing harness so the landed route also prints `useLocation().state`; a successful geocode reply `{ lat, lng, label: 'Danforth Ave, Toronto' }` navigates with that label in state, and the displayed path and search still contain neither the typed text nor the label.
- [ ] **Step 2: Run to verify they fail.** `cd /tmp/agy-s3c/webapp && npx vitest run src/lib/nearestFirst.test.ts src/components/map/components/NearestSummary.test.tsx src/components/landing/LookupBox.test.tsx` (expect failures: modules missing, state not passed). Watch the failures; fix the tests, not the expectation, if they fail for the wrong reason.
- [ ] **Step 3: Implement `nearestFirst.ts`** with the exact signatures above (no React or Leaflet imports; a comment on why sorting and the id tie-break make the result stable).
- [ ] **Step 4: Implement `NearestSummary`.** Glass pill in the style above, text per Step 1, one `<button>` "Show more nearby" with a visible focus ring (`outline: 2px solid #48F6C1`, `outlineOffset: 2`). Radius shown as km (`radiusM / 1000`).
- [ ] **Step 5: Pass the label.** `LookupBox`: `navigate(lookupUrl(result.lat, result.lng), { state: { label: result.label } })`; keep the existing comment about the URL and add that the label deliberately stays out of it.
- [ ] **Step 6: `FacilityMarkerLayer` and the icon.** Add optional `openIds`; markers in the set open their popup after mount (`Popup` with `autoClose={false}` and `closeOnClick={false}` for those, ref + effect calling `openPopup()`), and `mouseout` does not close a marker in the set. Add `lookupPinIcon` in `icons.ts` (distinct from `manualPinIcon` and `userIcon`; artwork left to the builder).
- [ ] **Step 7: Wire `MapPanel`.**
  - Read the label with `readPinLabel(useLocation().state)`.
  - `nearestMode` state starts true when `lookupAnchor` exists and the layout is desktop (`!isMobile`); set false by "Show more nearby" and by `placePin` from a map click.
  - While `nearestMode`, call `useProximitySearch(anchor, LOOKUP_PROXIMITY, 'all')`; otherwise as today. If the request errors, treat `nearestMode` as off.
  - Derive `selectNearest(proximityResults, categoryFilter)` and `countByCategory(proximityResults)` with `useMemo`; chip counts use the latter while `nearestMode` is on; `displayedFacilities` is the shown facilities joined to `facilities` by id (empty while loading); `openIds` is the set of their ids; `distanceMap` stays as is.
  - Render `NearestSummary` in the existing top-left overlay stack under the chips, only while `nearestMode`.
  - Fit the map to the pin plus shown facilities (padding, max zoom 16) in `nearestMode`; `ProximityAnchorView` keeps its current behaviour once the mode is off.
  - Pin: `lookupPinIcon` marker at the lookup anchor with an open popup `Near <label>` (or `Searched location` without a label) while its coordinates are still the pin; the existing orange marker for a visitor-placed pin. Label rendered as a React text node.
  - Do not change `ChatPanel`, `Home`, mobile paths, or the proximity dropdown options.
- [ ] **Step 8: Run the unit tests and the repo checks.** `cd /tmp/agy-s3c/webapp && npx vitest run && npx tsc -b && npm run lint`; expect all pass and no new lint errors (existing warnings stay).
- [ ] **Step 9: Browser check (Playwright CLI, local stack).** From the main repo directory: `make ROOT=/tmp/agy-s3c -o migrate-local -o infra-up local-up` (never the web dev server without the Makefile).
  - 1440 x 900 and 1024 x 768 at `/app?lat=43.6793&lng=-79.3517` (navigated from the landing lookup box once, so the label is in state; also direct, to see "Searched location"): 3 markers with open popups, labelled pin, chip counts, summary line, no horizontal scroll, legend and recentre button visible.
  - Click a type chip: the 3 shown change. Click "Show more nearby": the S3b 10 km view returns.
  - 390 x 844: unchanged mobile layout.
  - Save screenshots under `.playwright-mcp/` and report anything off.
- [ ] **Step 10: Commit (after the user's approval of the message):** `feat: show the nearest three places first on lookup arrivals`. Stage the files above in one `git add <files>`. Then `graphify update .`.

## Self-review
- Spec coverage: nearest 3 with open popups and widening (Steps 3, 6, 7), chip counts (Steps 3, 7), labelled pin via state (Steps 5, 7), Show more (Steps 4, 7), non-lookup and mobile unchanged (Steps 7, 9), failure and empty paths (Steps 1, 7), URL and storage rule (Steps 1, 5), tests first (Steps 1-2).
- Types consistent: `selectNearest`, `countByCategory`, `readPinLabel`, `NearestSummaryProps`, `openIds` named identically throughout.
- Proportion: one task, one commit, matches a small-change spec.
