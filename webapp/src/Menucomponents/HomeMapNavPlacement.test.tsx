// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { MemoryRouter } from "react-router-dom"
import Home from "./Home"

// The row legend at the bottom left is about 450 px wide from left 12: the map bar must start to its right.
const LEGEND_RIGHT_EDGE = 12 + 450
vi.mock("../lib/guestEvents", () => ({ postCallEmergencyTapped: vi.fn() }))
vi.mock("../components/map", () => ({ MapPanel: () => <div data-testid="map" /> }))
vi.mock("../components/map/components/MapNavBar", () => ({ MapNavBar: () => <div data-testid="nav-bar" /> }))
vi.mock("../hooks/useMapNavView", () => ({
  useMapNavView: () => ({ mode: "enforce", showBar: true, mapView: null, onMapViewChange: vi.fn(), nav: { status: "idle" } }),
}))
vi.mock("./subcomponent/ChatPanel", () => ({ ChatPanel: () => <div data-testid="chat" /> }))
vi.mock("./subcomponent/CollapsedChatEntry", () => ({ CollapsedChatEntry: () => <div data-testid="rail" /> }))
vi.mock("../components/auth/LoginModal", () => ({ LoginModal: () => null }))
vi.mock("../components/auth/UserMenu", () => ({ UserMenu: () => null }))
vi.mock("../components/WebNavBar", () => ({ WebNavBar: () => null }))
vi.mock("../auth/useAuth", () => ({ useAuth: () => ({ user: { id: "g" }, isGuest: true }) }))
vi.mock("../hooks/useProfile", () => ({ useProfile: () => ({ profile: null }) }))
vi.mock("../hooks/useGeolocation", () => ({ useGeolocation: () => ({ coords: null }) }))
vi.mock("../hooks/useConfig", () => ({ useConfig: () => ({ lookup_enabled: true }) }))
vi.mock("../hooks/useTriageState", () => ({
  useTriageState: () => ({
    triage: { active: false, sessionId: null }, applyTriageResult: vi.fn(), changeMode: vi.fn(),
    selectFacility: vi.fn(), reset: vi.fn(),
  }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement
afterEach(() => { act(() => root?.unmount()); host.remove(); root = null })

describe("map bar placement on the desktop map", () => {
  it("starts_to_the_right_of_the_legend", () => {
    host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host)
    act(() => root!.render(
      <MemoryRouter initialEntries={["/app"]}>
        <Home facilities={[]} facilitiesLoading={false} conversationsCache={null} sendMessage={vi.fn()}
          createSession={vi.fn()} loadOlderMessages={vi.fn()} busyUntil={null} />
      </MemoryRouter>,
    ))
    const wrapper = host.querySelector<HTMLElement>('[data-testid="map-nav"]')!
    expect(parseInt(wrapper.style.left, 10)).toBeGreaterThanOrEqual(LEGEND_RIGHT_EDGE)
  })
})
