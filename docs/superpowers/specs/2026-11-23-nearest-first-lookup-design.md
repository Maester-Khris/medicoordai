# Nearest-first results for lookup arrivals (S3c)

Date: 2026-11-23 · Size: small change (one task) · Status: draft for review · Depends on: address lookup (S3, `tmp/agy-lookup`) and the map-first layout (S3b, `tmp/agy-s3b`)

## Intent and why
After S3b, a visitor who types an address lands on a full-width map, but the first view is still empty and noisy: about 40 equal dots in a 10 km radius, none labelled, and the captured position (the pin) carries no text either. The visitor asked "where is care near this address?" and the screen does not answer. The answer should be a few specific places with their details already visible.

Decided with the user on 2026-11-22 (defaults in handoff section 13 confirmed unchanged on 2026-11-22 evening): show the 3 nearest places with their popups already open, widen the search only as far as needed to find 3, make the type chips count what is nearby, and label the pin with what the visitor looked up.

## Goals
- A desktop lookup arrival opens on the 3 nearest facilities (after the type filter), each with its popup open (name, type, distance, wait time when known). The map is fitted to the pin plus those 3.
- The search radius starts at 2 km and widens to 5 km, then 10 km, only until at least 3 are found. If fewer than 3 exist within 10 km, show what exists.
- The type chips (All / Hospital / Walk-in / Residential) show counts of the nearby set (for example "Hospital (2)") instead of the city-wide totals. The default stays All.
- The pin is visually distinct and its popup, open on arrival, reads "Near <label>", where the label is the text the geocoder returned. The label travels in navigation state, never in the URL.
- A "Show more nearby" control returns to today's 10 km view with all nearby facilities.

## Non-goals
- Any backend change, new endpoint, new flag, or new query parameter. `GET /facilities/nearby` has no limit parameter and already returns up to 50 results sorted by distance with `distance_m` and `wait_minutes`; the selection is client-side.
- Changing mobile (390 px layout) or any `/app` visit that is not a lookup arrival (GPS, no parameters, a hand-typed `/app?lat&lng` URL gets nearest-first like a lookup arrival, which is acceptable, as in S3b).
- Directions, routing, or the agentic navigation sprint's terminal bar.
- Remembering the chosen filter, or re-entering nearest-first after leaving it.

## Anti-goals (a failure even if it works)
- The typed address, or its geocoded label, appearing in the URL, `localStorage`, a log line, or an analytics event.
- Open popups piling on top of each other, or covering the pin, the chips, or the legend at 1024 px wide.
- Hiding the fact that results are limited: the visitor must be able to see "3 nearest within 2 km" and reach everything.
- A blank map or a stuck loading state when the nearby request fails.

## Constraints
- TypeScript strict, no `any`, props interfaces; no new npm package.
- Existing look (glass panels, mint `#48F6C1`, muted `#7AA0B0`, the facility category colours); no new visual direction.
- Pure logic is unit-tested with vitest; components with jsdom and `act`, as in `CollapsedChatEntry.test.tsx`. Leaflet itself is not unit-tested (jsdom has no layout); it is verified in the browser.
- The label is rendered as a React text node (never as HTML).
- Severity values are not touched.

## Approaches considered
1. **One fetch at 10 km, everything derived client-side (chosen).** `useProximitySearch` already returns up to 50 nearby results, nearest first, with distance and wait. The nearest-3, the 2 -> 5 -> 10 km widening and the chip counts are pure functions over that one list. No extra requests, no backend change, trivially testable.
2. **Three requests, one per radius (2, 5, 10 km).** Rejected: up to three round trips on arrival, adds 2 km and 5 km options to `PROXIMITY_OPTIONS` (which feeds the visible radius dropdown), and the chip counts would need yet another fetch.
3. **Add a `limit` parameter to the backend.** Rejected: contract change for something the client can do, and the 50-row response is small.

Note on chip counts: with approach 1 the type filter is applied client-side, so while nearest-first is on, `useProximitySearch` is asked for category `all` and the chips filter the list in memory. The counts therefore stay stable when a chip is chosen. The counts cover the 10 km set (capped at 50 by the API), and the summary line says which radius the shown places came from.

## Design
- **Pure module `webapp/src/lib/nearestFirst.ts`:**
  - `NEAREST_LIMIT = 3`, `RADIUS_STEPS_M = [2000, 5000, 10000]`.
  - `selectNearest(results: NearbyFacility[], category: CategoryFilter): { shown: NearbyFacility[]; radiusM: number | null }`: filters by category, sorts by `distance_m` ascending (ties by `facility_id`, so it is stable), walks the radius steps and returns the first step with at least 3 inside (the 3 nearest), or at the last step whatever is inside (possibly fewer than 3, possibly none, then `radiusM` is the last step), or `{ shown: [], radiusM: null }` for an empty list.
  - `countByCategory(results: NearbyFacility[]): Record<CategoryFilter, number>`.
  - `readPinLabel(state: unknown): string | null`: accepts only `{ label: string }`, trims, rejects empty, caps at 120 characters (the same cap as the lookup input), otherwise null.
- **Where the label comes from:** `LookupBox` calls `navigate(lookupUrl(lat, lng), { state: { label } })` with the geocoder's `label`. `MapPanel` reads `useLocation().state` through `readPinLabel`. Browser history keeps navigation state across a reload; a hand-typed URL has none, and the pin popup then says "Searched location".
- **Mode:** nearest-first is on when the page has a lookup anchor, the layout is desktop, the visitor has not pressed "Show more nearby", has not placed their own pin, and the nearby request succeeded. It is off in every other case, and the map then behaves exactly as in S3b. While the nearby request is loading, no facility markers are drawn (rather than a flash of 300 dots). If the request fails, nearest-first is off and today's view appears.
- **Map view:** in nearest-first mode the map is fitted to the pin plus the shown facilities (padding, max zoom 16) instead of the fixed 10 km zoom. The existing recentre-on-radius behaviour is unchanged once the mode is off.
- **Markers and popups:** `FacilityMarkerLayer` gets an optional `openIds` set; those markers open their popup on mount (popups that do not auto-close or close on map click), and the hover-out handler does not close them. Only the 3 shown markers are rendered, the rest are hidden, not dimmed. The popup content is the existing `UnifiedFacilityPopup` (it already shows distance and wait time).
- **Summary control:** a small component `NearestSummary` in the existing top-left overlay stack under the chips: "3 nearest within 2 km" with a "Show more nearby" button; when none exist, "No <type> places within 10 km" with the same button. A real `<button>`, keyboard reachable, visible focus ring.
- **Pin:** a distinct icon from the orange manual pin and the user's own GPS dot, with an open popup "Near <label>". Choosing a type chip recomputes the nearest 3 of that type with the same widening.
- **Leaving the mode:** "Show more nearby" or the visitor clicking the map to place their own pin turns it off. The pin label belongs to the lookup pin only, so a visitor's own pin reverts to the existing "Search from here" popup.

## Verification
- Unit (vitest): `selectNearest` (3 inside 2 km stays at 2 km; 1 inside 2 km and 3 inside 5 km widens to 5; fewer than 3 inside 10 km returns them all at 10 km; none returns empty at 10 km; unsorted input; category filter applied before counting; stable order for equal distances), `countByCategory`, `readPinLabel` (valid, empty, whitespace, non-string, missing, over-long). jsdom: `NearestSummary` text for 3 / fewer / none, button calls the callback; `LookupBox` navigates with the label in state and not in the URL (extends the existing test).
- Browser (Playwright, local stack, `/app?lat=43.6793&lng=-79.3517`) at 1440 x 900 and 1024 x 768: 3 markers with open popups, labelled pin, chip counts match the nearby set, "Show more nearby" restores the 10 km view, choosing a chip changes the 3 shown, no horizontal scroll, legend and recentre button not covered. 390 x 844: unchanged.
- `tsc -b`, the full vitest suite, lint no new errors.

## Left to the builder
Pin icon artwork, popup placement offsets so three open popups do not overlap at 1024 px (within the existing look), padding values for the fit.

## Lenses
- **brainstorming:** the three approaches above, with the user's confirmed defaults as the choice constraint; scope kept to the user's three complaints.
- **clean-architecture:** the decision logic lives in a pure module with no React or Leaflet imports; `MapPanel` composes it, `FacilityMarkerLayer` and `NearestSummary` are details behind small props.
- **pragmatic-programmer:** DRY and orthogonal (one fetch, one list, three derived views); YAGNI (no limit parameter, no radius options added, no persistence); the label is state, not a URL parameter, preserving the rule that typed text never reaches the URL.
- **clean-code:** small named functions, one decision each (`selectNearest`, `countByCategory`, `readPinLabel`); named constants for 3 and the radius steps.
- **frontend-design:** details visible without interaction, a summary line that says plainly what is shown and why, a single clear escape ("Show more nearby"), existing visual language.
- **test-driven-development:** pure functions and components are specified by failing tests first (plan Step 1).

## Revision 2026-11-29: counts that match the map, all screen sizes

Decided by the owner after a visual check. Where this section differs from the text above, this section wins.

- **Chips:** in a lookup visit only the selected chip has a number: the places drawn on the map. No number while loading. This replaces the counts of the whole nearby set. Visits without a lookup keep their totals.
- **Choosing a type** shows the nearest places of that type. The nearby request carries the type, so the API's 50-row limit applies within it.
- **Labels:** the distance dropdown is hidden in the nearest view; the desktop top-right label reads "N OF M SHOWN". A summary for one type names it. A capped result is "50 nearest within 10 km", never "all".
- **Empty results:** when the hours or wait filters, or the row limit, may have removed places, the summary says "No matching places" and does not claim none exist. With nothing shown there is no "Show more" button. An empty type stays empty after leaving the nearest view.
- **Small screens (1023 px and below):** the nearest view applies here too (this reverses the mobile non-goal). The Facilities tab lists the same places in the same order.
- **Popups, every width:** only the nearest popup opens on arrival and one is open at a time (replaces the open-popups design above). The map fit and popup pan stay clear of the controls, screen edges, legend and bottom panel. 5 and 10 places refit without zooming in.
- **Shared locations, all maps:** places with identical coordinates are one marker with their number; its popup lists them all. Mixed types use the neutral marker. Chips and lists still count places.
- **Search pin:** tapping it does nothing, so the view stays. Summaries name the type ("3 nearest hospitals").
- **Open:** the popup can cover the search label when the nearest place lies below the pin.
- **Known limit:** the hours and wait filters run after the 50-row limit; fixing that needs a backend change.

