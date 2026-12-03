import { describe, expect, it } from "vitest"
import type { Facility } from "@shared/types"
import cases from "@shared/mapNavCases.json"
import { validateMapPlan } from "./mapNavValidator"

interface SharedCase {
  name: string
  plan: unknown
  origins: { hasUserCoords: boolean; hasAnchor: boolean }
  facility_ids: string[]
  expect: string
  layers: string[]
}

function makeFacility(id?: string, name = "Toronto General"): Facility {
  const base: Facility = {
    name,
    category: "hospital",
    source_facility_type: "general",
    accepted_severity: ["routine", "moderate", "urgent", "emergent"],
    address: "200 Elizabeth St, Toronto, ON",
    lat: 43.659,
    lng: -79.3887,
  }
  return id === undefined ? base : { ...base, id }
}

const clientCases = (cases as SharedCase[]).filter((c) => c.layers.includes("client"))

describe("shared mapNavCases", () => {
  it.each(clientCases)("$name", (c) => {
    const facilities = c.facility_ids.map((id) => makeFacility(id))
    const res = validateMapPlan(c.plan, facilities, c.origins)
    if (c.expect === "ok") {
      expect(res.ok).toBe(true)
    } else {
      expect(res).toEqual({ ok: false, reason: c.expect })
    }
  })
})

describe("validateMapPlan named cases", () => {
  it("rejects_whole_plan_when_any_step_invalid", () => {
    const plan = {
      steps: [
        { action: "set_category", category: "hospital" },
        { action: "set_proximity", radius_km: 10 },
        { action: "focus_facility", target: "nope" },
      ],
    }
    const res = validateMapPlan(plan, [makeFacility("fac-1")], {
      hasUserCoords: false,
      hasAnchor: false,
    })
    expect(res).toEqual({ ok: false, reason: "unknown_facility_id" })
  })

  it("rejects_radius_as_string_float_zero_negative_51", () => {
    const badValues: unknown[] = ["10", 5.5, 0, -1, 51]
    for (const radius_km of badValues) {
      const proxRes = validateMapPlan(
        { steps: [{ action: "set_proximity", radius_km }] },
        [],
        { hasUserCoords: true, hasAnchor: true },
      )
      expect(proxRes).toEqual({ ok: false, reason: "out_of_range" })

      const searchRes = validateMapPlan(
        {
          steps: [
            {
              action: "search_facilities",
              category: "all",
              open_now: false,
              origin: "user",
              radius_km,
              sort: "distance",
              limit: 5,
            },
          ],
        },
        [],
        { hasUserCoords: true, hasAnchor: true },
      )
      expect(searchRes).toEqual({ ok: false, reason: "out_of_range" })
    }
  })

  it("facility_without_id_is_not_a_valid_target", () => {
    const facilities = [
      makeFacility(undefined, "No Id Clinic"),
      makeFacility("fac-1", "Valid Hospital"),
    ]
    const origins = { hasUserCoords: false, hasAnchor: false }

    expect(
      validateMapPlan({ steps: [{ action: "focus_facility", target: "" }] }, facilities, origins),
    ).toEqual({ ok: false, reason: "unknown_facility_id" })

    expect(
      validateMapPlan(
        { steps: [{ action: "focus_facility", target: "No Id Clinic" }] },
        facilities,
        origins,
      ),
    ).toEqual({ ok: false, reason: "unknown_facility_id" })

    expect(
      validateMapPlan(
        { steps: [{ action: "focus_facility", target: undefined }] },
        facilities,
        origins,
      ),
    ).toEqual({ ok: false, reason: "unknown_facility_id" })

    expect(
      validateMapPlan({ steps: [{ action: "emphasize", targets: [""] }] }, facilities, origins),
    ).toEqual({ ok: false, reason: "unknown_facility_id" })

    expect(
      validateMapPlan(
        { steps: [{ action: "focus_facility", target: "fac-1" }] },
        facilities,
        origins,
      ).ok,
    ).toBe(true)
  })

  it("search_then_first_result_is_ok", () => {
    const res = validateMapPlan(
      {
        steps: [
          {
            action: "search_facilities",
            category: "hospital",
            open_now: false,
            origin: "user",
            radius_km: 15,
            sort: "distance",
            limit: 5,
          },
          { action: "focus_facility", target: "first_result" },
        ],
      },
      [],
      { hasUserCoords: true, hasAnchor: false },
    )
    expect(res.ok).toBe(true)
  })

  it("first_result_without_search_is_bad_reference", () => {
    const res = validateMapPlan(
      { steps: [{ action: "focus_facility", target: "first_result" }] },
      [makeFacility("fac-1")],
      { hasUserCoords: false, hasAnchor: false },
    )
    expect(res).toEqual({ ok: false, reason: "bad_reference" })
  })

  it("emphasize_over_10_ids_rejected", () => {
    const ids = ["f1", "f2", "f3", "f4", "f5", "f6", "f7", "f8", "f9", "f10", "f11"]
    const facilities = ids.map((id) => makeFacility(id))
    const res = validateMapPlan(
      { steps: [{ action: "emphasize", targets: ids }] },
      facilities,
      { hasUserCoords: false, hasAnchor: false },
    )
    expect(res).toEqual({ ok: false, reason: "unknown_facility_id" })
  })

  it("unknown_key_lat_rejected_as_extra_fields", () => {
    const res = validateMapPlan(
      { steps: [{ action: "center_view", target: "downtown", lat: 43.6532 }] },
      [],
      { hasUserCoords: false, hasAnchor: false },
    )
    expect(res).toEqual({ ok: false, reason: "extra_fields" })
  })
})
