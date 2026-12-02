// @vitest-environment jsdom
import { describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot } from "react-dom/client"
import type { TriageResult } from "../../../shared/types"
import { useTriageState } from "./useTriageState"

vi.mock("../lib/config", () => ({ getConfig: async () => ({ routes_up_front: 1 }) }))
vi.mock("../lib/guestEvents", () => ({ postModeChanged: vi.fn(), postRouteDrawn: vi.fn() }))
vi.mock("../lib/routesClient", () => ({ fetchRoutes: async () => null }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACILITY = { id: "f-1", name: "F", lat: 43.6, lng: -79.3 }
const result = (facility: unknown): TriageResult => ({
  severity: "urgent", reasoning: "r", recommended_facility: facility, nearby_facilities: [],
} as unknown as TriageResult)

describe("useTriageState session", () => {
  it("keeps the chat session on the result, with or without a facility, and reset clears it", async () => {
    let api!: ReturnType<typeof useTriageState>
    function Probe() { api = useTriageState(); return null }
    const root = createRoot(document.createElement("div"))
    act(() => root.render(<Probe />))
    expect(api.triage.sessionId).toBeNull()

    await act(async () => { await api.applyTriageResult(result(FACILITY), null, "s-1") })
    expect(api.triage.sessionId).toBe("s-1")
    await act(async () => { await api.applyTriageResult(result(null), null, "s-2") })
    expect(api.triage.sessionId).toBe("s-2")
    act(() => api.reset())
    expect(api.triage.sessionId).toBeNull()
    act(() => root.unmount())
  })
})
