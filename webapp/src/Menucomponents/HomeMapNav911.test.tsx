// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { MemoryRouter } from "react-router-dom"
import Home from "./Home"
import { EMERGENCY_COPY } from "../lib/emergency"

// The 911 line is static page content: it must stay on screen whatever the map bar is showing.
const H = vi.hoisted(() => ({ status: "idle" as string }))
vi.mock("../lib/guestEvents", () => ({ postCallEmergencyTapped: vi.fn() }))
vi.mock("../components/map", () => ({ MapPanel: () => <div data-testid="map" /> }))
vi.mock("../components/map/components/MapNavBar", () => ({
  MapNavBar: (props: { nav: { status: string } }) => <div data-testid="nav-bar">{props.nav.status}</div>,
}))
vi.mock("../hooks/useMapNavView", () => ({
  useMapNavView: () => ({
    mode: "enforce", showBar: true, mapView: null, onMapViewChange: vi.fn(), nav: { status: H.status },
  }),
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

describe("911 on the desktop map while the map bar shows an outcome", () => {
  it.each(["idle", "loading", "applied", "red_flag", "empty", "rejected", "unavailable"])("%s", status => {
    H.status = status
    host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host)
    act(() => root!.render(
      <MemoryRouter initialEntries={["/app"]}>
        <Home facilities={[]} facilitiesLoading={false} conversationsCache={null} sendMessage={vi.fn()}
          createSession={vi.fn()} loadOlderMessages={vi.fn()} busyUntil={null} />
      </MemoryRouter>,
    ))
    expect(host.querySelector('[data-testid="nav-bar"]')?.textContent).toBe(status)
    const trigger = host.querySelector<HTMLElement>('[data-testid="map-emergency"] button, [data-testid="map-emergency"] a')
    expect(trigger?.textContent).toBe(EMERGENCY_COPY.button)
  })
})
