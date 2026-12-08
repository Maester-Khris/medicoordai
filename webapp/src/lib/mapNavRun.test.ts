import { describe, expect, it } from "vitest"
import type { Facility, MapNavPlan, MapViewState } from "@shared/types"
import { validateMapPlan } from "./mapNavValidator"
import { buildAlternatives, renderMapAnswer, runMapPlan } from "./mapNavRun"

const ORIGIN = { lat: 43.6532, lng: -79.3832 }
const ANCHOR = { lat: 43.66, lng: -79.39 }
const ORIGINS = { user: ORIGIN, anchor: ANCHOR, downtown: ORIGIN }

function baseView(): MapViewState {
  return {
    categoryFilter: "all",
    openNow: false,
    open24h: false,
    openWeekends: false,
    waitTime: "all",
    radius_km: null,
    highlightedIds: [],
    nearestMode: false,
    nearestLimit: 3,
    manualPin: null,
    selectedFacilityId: null,
    center: null,
    zoom: null,
  }
}

function makeFacility(
  overrides: Partial<Facility> & { name: string; lat: number; lng: number },
): Facility {
  return {
    category: "hospital",
    source_facility_type: "general",
    accepted_severity: ["routine", "moderate", "urgent", "emergent"],
    address: "Toronto, ON",
    ...overrides,
  }
}

describe("mapNavRun", () => {
  it("folds_all_steps_into_one_state", () => {
    const current = baseView()
    const before = structuredClone(current)
    const plan: MapNavPlan = {
      steps: [
        { action: "set_category", category: "hospital" },
        { action: "set_hours", filter: "open_now", enabled: true },
        { action: "set_proximity", radius_km: 10 },
        { action: "center_view", target: "downtown" },
      ],
    }

    const { next, result } = runMapPlan(current, plan, [], ORIGINS)

    expect(result.end).toBe("applied")
    expect(next.categoryFilter).toBe("hospital")
    expect(next.openNow).toBe(true)
    expect(next.radius_km).toBe(10)
    expect(next.center).toEqual([ORIGIN.lat, ORIGIN.lng])
    expect(current).toEqual(before)
    expect(next).not.toBe(current)
  })

  it("search_orders_by_distance_never_wait", () => {
    const facilities = [
      makeFacility({
        id: "far",
        name: "Far Clinic",
        category: "ambulatory",
        lat: 43.68,
        lng: -79.3832,
        wait_minutes: 5,
      }),
      makeFacility({
        id: "near",
        name: "Near Clinic",
        category: "ambulatory",
        lat: 43.658,
        lng: -79.3832,
        wait_minutes: 120,
      }),
    ]
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "ambulatory",
          open_now: false,
          origin: "user",
          radius_km: 10,
          sort: "distance",
          limit: 5,
        },
      ],
    }

    const { result } = runMapPlan(baseView(), plan, facilities, ORIGINS)

    expect(result.end).toBe("applied")
    expect(result.results.map((f) => f.id)).toEqual(["near", "far"])
  })

  it("radius_5_and_1_km_filter_by_distance", () => {
    const facilities = [
      makeFacility({ id: "f-05", name: "0.5 km", lat: 43.658, lng: -79.3832 }),
      makeFacility({ id: "f-3", name: "3 km", lat: 43.68, lng: -79.3832 }),
      makeFacility({ id: "f-8", name: "8 km", lat: 43.725, lng: -79.3832 }),
    ]

    const res5 = runMapPlan(
      baseView(),
      {
        steps: [
          {
            action: "search_facilities",
            category: "all",
            open_now: false,
            origin: "user",
            radius_km: 5,
            sort: "distance",
            limit: 10,
          },
        ],
      },
      facilities,
      ORIGINS,
    )
    expect(res5.result.results.map((f) => f.id)).toEqual(["f-05", "f-3"])

    const res1 = runMapPlan(
      baseView(),
      {
        steps: [
          {
            action: "search_facilities",
            category: "all",
            open_now: false,
            origin: "user",
            radius_km: 1,
            sort: "distance",
            limit: 10,
          },
        ],
      },
      facilities,
      ORIGINS,
    )
    expect(res1.result.results.map((f) => f.id)).toEqual(["f-05"])
  })

  it("first_result_resolves_to_nearest_and_sets_selected_id", () => {
    const facilities = [
      makeFacility({ id: "far", name: "Far Hospital", lat: 43.68, lng: -79.3832 }),
      makeFacility({ id: "near", name: "Near Hospital", lat: 43.658, lng: -79.3832 }),
    ]
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "hospital",
          open_now: false,
          origin: "user",
          radius_km: 10,
          sort: "distance",
          limit: 5,
        },
        { action: "focus_facility", target: "first_result" },
      ],
    }

    const { next, result } = runMapPlan(baseView(), plan, facilities, ORIGINS)

    expect(result.end).toBe("applied")
    expect(next.selectedFacilityId).toBe("near")
    expect(next.highlightRequest?.id).toBe("near")
  })

  it("all_results_sets_highlighted_ids", () => {
    const facilities = [
      makeFacility({ id: "f1", name: "Hospital 1", lat: 43.658, lng: -79.3832 }),
      makeFacility({ name: "No ID Hospital", lat: 43.662, lng: -79.3832 }),
      makeFacility({ id: "f2", name: "Hospital 2", lat: 43.68, lng: -79.3832 }),
    ]
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "hospital",
          open_now: false,
          origin: "user",
          radius_km: 10,
          sort: "distance",
          limit: 5,
        },
        { action: "emphasize", targets: "all_results" },
      ],
    }

    const { next, result } = runMapPlan(baseView(), plan, facilities, ORIGINS)

    expect(result.end).toBe("applied")
    expect(next.highlightedIds).toEqual(["f1", "f2"])
  })

  it("empty_search_ends_no_match_and_returns_current_state_unchanged", () => {
    const current = baseView()
    const facilities = [
      makeFacility({ id: "f-8", name: "8 km Hospital", lat: 43.725, lng: -79.3832 }),
    ]
    const plan: MapNavPlan = {
      steps: [
        { action: "set_category", category: "hospital" },
        {
          action: "search_facilities",
          category: "hospital",
          open_now: false,
          origin: "user",
          radius_km: 1,
          sort: "distance",
          limit: 5,
        },
        { action: "focus_facility", target: "first_result" },
      ],
    }

    const { next, result } = runMapPlan(current, plan, facilities, ORIGINS)

    expect(result.end).toBe("no_match")
    expect(result.results).toEqual([])
    expect(next).toBe(current)
  })

  it("no_match_alternatives_widen_10_25_50_then_hospitals", () => {
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "ambulatory",
          open_now: false,
          origin: "user",
          radius_km: 5,
          sort: "distance",
          limit: 5,
        },
      ],
    }

    const scenarios: { facilities: Facility[]; expectedLabel: string }[] = [
      {
        facilities: [
          makeFacility({ id: "c-8", name: "8 km Clinic", category: "ambulatory", lat: 43.725, lng: -79.3832 }),
        ],
        expectedLabel: "Widen to 10 km",
      },
      {
        facilities: [
          makeFacility({ id: "c-18", name: "18 km Clinic", category: "ambulatory", lat: 43.82, lng: -79.3832 }),
        ],
        expectedLabel: "Widen to 25 km",
      },
      {
        facilities: [
          makeFacility({ id: "c-36", name: "36 km Clinic", category: "ambulatory", lat: 43.98, lng: -79.3832 }),
        ],
        expectedLabel: "Widen to 50 km",
      },
      {
        facilities: [
          makeFacility({ id: "h-8", name: "8 km Hospital", category: "hospital", lat: 43.725, lng: -79.3832 }),
        ],
        expectedLabel: "Show hospitals instead",
      },
    ]

    for (const scenario of scenarios) {
      const alternatives = buildAlternatives(plan, scenario.facilities, ORIGINS)
      expect(alternatives.length).toBeGreaterThanOrEqual(1)
      expect(alternatives.length).toBeLessThanOrEqual(3)
      expect(alternatives.some((a) => a.label === scenario.expectedLabel)).toBe(true)

      for (const alt of alternatives) {
        expect(
          validateMapPlan(alt.plan, scenario.facilities, { hasUserCoords: true, hasAnchor: true }).ok,
        ).toBe(true)
      }
    }
  })

  it("answer_says_unknown_for_missing_hours_and_wait", () => {
    const facilities = [
      makeFacility({
        id: "f1",
        name: "St. Michael's Hospital",
        lat: 43.658,
        lng: -79.3832,
        weekday_hours: null,
        wait_minutes: null,
      }),
    ]
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "hospital",
          open_now: false,
          origin: "user",
          radius_km: 10,
          sort: "distance",
          limit: 5,
        },
      ],
    }

    const { result } = runMapPlan(baseView(), plan, facilities, ORIGINS)
    const answer = renderMapAnswer(result, plan)

    expect(answer).toContain("St. Michael's Hospital")
    expect(answer).toMatch(/hours.*unknown/i)
    expect(answer).toMatch(/wait.*unknown/i)
  })

  it("search_sets_the_map_radius_and_the_answer_states_no_count", () => {
    const facilities = Array.from({ length: 6 }, (_, i) =>
      makeFacility({ id: `h${i}`, name: `Hospital ${i}`, category: "hospital", lat: 43.6532 + i * 0.002, lng: -79.3832 }),
    )
    const plan: MapNavPlan = {
      steps: [{ action: "search_facilities", category: "hospital", open_now: false, origin: "user", radius_km: 10, sort: "distance", limit: 2 }],
    }

    // A search alone (no set_proximity step) must still narrow the map to the radius it searched.
    const { next, result } = runMapPlan(baseView(), plan, facilities, ORIGINS)
    expect(next.radius_km).toBe(10)

    // The map's own marker count (server proximity query, capped) can differ from the search, so the answer never quotes one.
    const answer = renderMapAnswer(result, plan)
    expect(answer).not.toMatch(/\d+ facilit/)
    expect(answer).not.toContain("highlighted") // only an emphasize step highlights markers
    expect(answer).toContain("Hospital 0")
  })

  it("search_alone_sets_the_map_open_now_and_category_filters_it_searched", () => {
    const facilities = [
      makeFacility({ id: "h", name: "Hospital", category: "hospital", lat: 43.6532, lng: -79.3832 }),
      makeFacility({ id: "c", name: "Clinic", category: "ambulatory", lat: 43.6540, lng: -79.3832 }),
    ]
    const search = (category: "all" | "ambulatory", open_now: boolean): MapNavPlan => ({
      steps: [{ action: "search_facilities", category, open_now, origin: "user", radius_km: 10, sort: "distance", limit: 5 }],
    })

    const open = runMapPlan(baseView(), search("ambulatory", true), facilities, ORIGINS).next
    expect(open.openNow).toBe(true)
    expect(open.categoryFilter).toBe("ambulatory")

    // A search that does not ask for open-now or a category must not touch those filters.
    const plain = runMapPlan(baseView(), search("all", false), facilities, ORIGINS).next
    expect(plain.openNow).toBe(false)
    expect(plain.categoryFilter).toBe("all")
  })

  it("a_search_alone_highlights_the_nearest_result_and_an_emphasize_plan_keeps_its_own_ids", () => {
    const facilities = [
      makeFacility({ id: "far", name: "Far", category: "hospital", lat: 43.70, lng: -79.3832 }),
      makeFacility({ id: "near", name: "Near", category: "hospital", lat: 43.6540, lng: -79.3832 }),
    ]
    const search = { action: "search_facilities", category: "hospital", open_now: false, origin: "user", radius_km: 10, sort: "distance", limit: 5 } as const
    const alone = runMapPlan(baseView(), { steps: [search] }, facilities, ORIGINS).next
    expect(alone.highlightedIds).toEqual(["near"])

    const emphasized = runMapPlan(baseView(), { steps: [search, { action: "emphasize", targets: ["far"] }] }, facilities, ORIGINS).next
    expect(emphasized.highlightedIds).toEqual(["far"])
  })

  it("answer_never_ranks_by_wait", () => {
    const facilities = [
      makeFacility({
        id: "near",
        name: "Nearer Clinic",
        category: "ambulatory",
        lat: 43.658,
        lng: -79.3832,
        wait_minutes: 95,
      }),
      makeFacility({
        id: "short-wait",
        name: "Shorter Wait Clinic",
        category: "ambulatory",
        lat: 43.68,
        lng: -79.3832,
        wait_minutes: 5,
      }),
    ]
    const plan: MapNavPlan = {
      steps: [
        {
          action: "search_facilities",
          category: "ambulatory",
          open_now: false,
          origin: "user",
          radius_km: 10,
          sort: "distance",
          limit: 5,
        },
      ],
    }

    const { result } = runMapPlan(baseView(), plan, facilities, ORIGINS)
    const answer = renderMapAnswer(result, plan)

    expect(answer).toContain("Nearer Clinic")
    expect(answer).not.toMatch(/nearest[^.]*Shorter Wait Clinic/i)
    expect(answer).not.toMatch(/shortest wait|lowest wait|fastest wait|ranked by wait/i)
  })

  it("clear_filters_resets_category_hours_radius_highlight", () => {
    const dirty: MapViewState = {
      ...baseView(),
      categoryFilter: "hospital",
      openNow: true,
      open24h: true,
      openWeekends: true,
      radius_km: 10,
      highlightedIds: ["f1"],
      selectedFacilityId: "f1",
    }

    const { next, result } = runMapPlan(
      dirty,
      { steps: [{ action: "clear_filters" }] },
      [],
      ORIGINS,
    )

    expect(result.end).toBe("applied")
    expect(next.categoryFilter).toBe("all")
    expect(next.openNow).toBe(false)
    expect(next.open24h).toBe(false)
    expect(next.openWeekends).toBe(false)
    expect(next.radius_km).toBeNull()
    expect(next.highlightedIds).toEqual([])
    expect(next.selectedFacilityId).toBeNull()
  })

  it("set_proximity_and_clear_filters_leave_the_lookup_nearest_view", () => {
    const nearest: MapViewState = { ...baseView(), nearestMode: true, radius_km: 10 }
    const radius = runMapPlan(nearest, { steps: [{ action: "set_proximity", radius_km: 5 }] }, [], ORIGINS)
    expect(radius.next.radius_km).toBe(5)
    expect(radius.next.nearestMode).toBe(false)
    const cleared = runMapPlan(nearest, { steps: [{ action: "clear_filters" }] }, [], ORIGINS)
    expect(cleared.next.radius_km).toBeNull()
    expect(cleared.next.nearestMode).toBe(false)
    // A plan that does not touch the radius keeps the nearest view.
    const category = runMapPlan(nearest, { steps: [{ action: "set_category", category: "hospital" }] }, [], ORIGINS)
    expect(category.next.nearestMode).toBe(true)
  })
})
