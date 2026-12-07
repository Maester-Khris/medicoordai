// @vitest-environment jsdom
// D5: a live bus time has no departure time, so the list rows say "(typical)". Mode chips and tiles
// keep their compact format; car, bike and walk rows are unchanged; estimates keep their "~".
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import type { RouteResult, TravelModeKey, TriageUIState } from "../../../../shared/types"
import { TriageCard } from "./TriageCard"
import { FacilityCardPanel } from "../mobile/FacilityCardPanel"

vi.mock("../../lib/guestEvents", () => ({ postDirectionsTapped: () => {}, postCallEmergencyTapped: () => {} }))
vi.mock("../../lib/directions", () => ({ DIRECTIONS_UNAVAILABLE: "n/a", openDirections: () => true }))
vi.mock("../../hooks/useConfig", () => ({ useConfig: () => ({ modes_enabled: ["car", "bike", "bus", "walk"] }) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const REC = { id: "f-1", name: "General Hospital", address: "1 St", category: "hospital", lat: 43.6, lng: -79.3, distanceKm: 1 }
const OTHER = { id: "f-2", name: "Other Clinic", address: "2 St", category: "ambulatory", lat: 43.61, lng: -79.3, distanceKm: 2 }

const state = (mode: TravelModeKey, estimated: boolean): TriageUIState => ({
  active: true, severity: "moderate", reasoning: "r", sessionId: "s-1",
  recommendedFacility: REC as unknown as TriageUIState["recommendedFacility"],
  nearbyFacilities: [OTHER] as unknown as TriageUIState["nearbyFacilities"],
  userCoords: null, recommendedFacilityId: "f-1", roadGeometry: null, travelMode: mode, routeLoading: false,
  routes: [
    { facilityId: "f-1", etaMinutes: 9, distanceKm: 1, geometry: null, estimated },
    { facilityId: "f-2", etaMinutes: 14, distanceKm: 2, geometry: null, estimated },
  ] as RouteResult[],
})

let root: Root | null = null
let host: HTMLDivElement
beforeEach(() => { host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host) })
afterEach(() => { act(() => root?.unmount()); host.remove(); root = null })

const desktopRow = (mode: TravelModeKey, estimated = false): string => {
  act(() => root!.render(<TriageCard triage={state(mode, estimated)} onModeChange={() => {}} onSelectFacility={() => {}} />))
  return host.querySelector('[data-testid="other-facility"]')!.textContent ?? ""
}
const desktopChip = (): string => host.querySelector('[data-testid="card-mode-bus"]')!.textContent ?? ""
const mobileText = (mode: TravelModeKey, estimated = false): string => {
  act(() => root!.render(<FacilityCardPanel triage={state(mode, estimated)} onGetDirections={() => {}} onModeChange={() => {}} />))
  return host.textContent ?? ""
}

describe("bus times read as typical in text rows", () => {
  it("desktop list row: a live bus time says (typical)", () => {
    expect(desktopRow("bus")).toContain("14 min (typical)")
  })

  it("desktop list row: an estimated bus time keeps ~ and no (typical)", () => {
    const row = desktopRow("bus", true)
    expect(row).toContain("~14 min")
    expect(row).not.toContain("typical")
  })

  it.each(["car", "bike", "walk"] as TravelModeKey[])("desktop list row: %s is unchanged", mode => {
    const row = desktopRow(mode)
    expect(row).toContain("14 min")
    expect(row).not.toContain("typical")
  })

  it("desktop mode chip keeps its compact format", () => {
    desktopRow("bus")
    expect(desktopChip()).toContain("9 min")
    expect(desktopChip()).not.toContain("typical")
  })

  it("mobile nearby row: a live bus time says (TYPICAL)", () => {
    expect(mobileText("bus")).toContain("14 MIN (TYPICAL)")
  })

  it.each(["car", "bike", "walk"] as TravelModeKey[])("mobile nearby row: %s is unchanged", mode => {
    const text = mobileText(mode)
    expect(text).toContain("14 MIN")
    expect(text).not.toMatch(/typical/i)
  })

  it("the word live is never added", () => {
    expect(desktopRow("bus")).not.toMatch(/\blive\b/i)
    expect(mobileText("bus")).not.toMatch(/\blive\b/i)
  })
})
