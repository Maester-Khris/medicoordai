// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import type { TriageUIState } from "../../../../shared/types"
import { TriageCard } from "./TriageCard"
import { EMERGENCY_COPY } from "../../lib/emergency"

const postDirectionsTapped = vi.fn()
const postCallEmergencyTapped = vi.fn()
vi.mock("../../lib/guestEvents", () => ({
  postDirectionsTapped: (...a: unknown[]) => postDirectionsTapped(...a),
  postCallEmergencyTapped: (...a: unknown[]) => postCallEmergencyTapped(...a),
}))
vi.mock("../../lib/directions", () => ({ DIRECTIONS_UNAVAILABLE: "n/a", openDirections: () => true }))
vi.mock("../../hooks/useConfig", () => ({ useConfig: () => ({ modes_enabled: ["car"] }) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACILITY = {
  id: "f-1", name: "General Hospital", address: "1 St", category: "hospital", lat: 43.6, lng: -79.3, distanceKm: 1,
}
const triage = (severity: "urgent" | "emergent"): TriageUIState => ({
  active: true, severity, reasoning: "r", sessionId: "s-9",
  recommendedFacility: FACILITY as unknown as TriageUIState["recommendedFacility"], nearbyFacilities: [],
  userCoords: null, routes: [], recommendedFacilityId: "f-1", roadGeometry: null,
  travelMode: "car", routeLoading: false,
})

let root: Root | null = null
let host: HTMLDivElement
const mount = (severity: "urgent" | "emergent") => {
  act(() => root!.render(<TriageCard triage={triage(severity)} onModeChange={() => {}} onSelectFacility={() => {}} />))
}
const clickText = (label: string) => {
  const el = Array.from(host.querySelectorAll("button, a")).find(b => b.textContent?.trim() === label) as HTMLElement
  act(() => el.click())
}

beforeEach(() => {
  postDirectionsTapped.mockReset(); postCallEmergencyTapped.mockReset()
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host)
})
afterEach(() => { act(() => root?.unmount()); host.remove(); root = null })

describe("TriageCard taps", () => {
  it("records directions against the result's chat session", () => {
    mount("urgent")
    clickText("Get Directions")
    expect(postDirectionsTapped).toHaveBeenCalledWith("s-9")
  })

  it("records an emergent 911 tap and ER directions against the same session", () => {
    mount("emergent")
    clickText(EMERGENCY_COPY.button)
    clickText("ER directions")
    expect(postCallEmergencyTapped).toHaveBeenCalledWith("s-9")
    expect(postDirectionsTapped).toHaveBeenCalledWith("s-9")
  })
})

describe("TriageCard patient text", () => {
  it("does not show the model's internal reasoning, which can name conditions", () => {
    const reasoning = "Possible internal injury or bleeding"
    act(() => root!.render(
      <TriageCard triage={{ ...triage("emergent"), reasoning }} onModeChange={() => {}} onSelectFacility={() => {}} />,
    ))
    expect(host.textContent).toContain("General Hospital")
    expect(host.textContent).not.toContain(reasoning)
  })
})
