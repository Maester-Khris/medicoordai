// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { MemoryRouter } from "react-router-dom"
import Home from "./Home"
import { EMERGENCY_COPY } from "../lib/emergency"

const H = vi.hoisted(() => ({ sessionId: null as string | null, tapped: vi.fn(), mapInset: vi.fn(), reset: vi.fn(), switchChat: null as null | (() => void) }))
vi.mock("../lib/guestEvents", () => ({ postCallEmergencyTapped: H.tapped }))
vi.mock("../components/map", () => ({
  MapPanel: (props: { bottomInset?: number }) => { H.mapInset(props.bottomInset); return <div data-testid="map" /> },
}))
vi.mock("./subcomponent/ChatPanel", () => ({
  ChatPanel: (props: { onSwitchConversation: () => void }) => { H.switchChat = props.onSwitchConversation; return <div data-testid="chat" /> },
}))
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
    triage: { active: false, sessionId: H.sessionId }, applyTriageResult: vi.fn(), changeMode: vi.fn(),
    selectFacility: vi.fn(), reset: H.reset,
  }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement
const mount = (search: string) => {
  window.history.replaceState({}, "", `/app${search}`)
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host)
  act(() => root!.render(
    <MemoryRouter initialEntries={[`/app${search}`]}>
      <Home facilities={[]} facilitiesLoading={false} conversationsCache={null} sendMessage={vi.fn()}
        createSession={vi.fn()} loadOlderMessages={vi.fn()} busyUntil={null} />
    </MemoryRouter>,
  ))
}
const button = () => host.querySelector<HTMLElement>('[data-testid="map-emergency"] button, [data-testid="map-emergency"] a')

afterEach(() => { act(() => root?.unmount()); host.remove(); root = null; H.sessionId = null; H.tapped.mockReset() })

describe("911 on the desktop map", () => {
  it("is visible on a lookup arrival, where the chat starts collapsed", () => {
    mount("?lat=43.6532&lng=-79.3832")
    expect(host.querySelector('[data-testid="rail"]')).not.toBeNull()
    const trigger = button()!
    expect(trigger.textContent).toBe(EMERGENCY_COPY.button)
    // not inside the hidden chat wrapper
    expect(trigger.closest('[style*="display: none"]')).toBeNull()
    act(() => trigger.click())
    expect(H.tapped).toHaveBeenCalledWith(null)
  })

  it("is also there without a lookup, and uses the result's chat session", () => {
    H.sessionId = "s-3"
    mount("")
    act(() => button()!.click())
    expect(H.tapped).toHaveBeenCalledWith("s-3")
  })

  it("lifts the map legend above the button and never grows past the map", () => {
    mount("")
    expect(H.mapInset.mock.lastCall![0]).toBeGreaterThanOrEqual(56)
    const box = host.querySelector<HTMLElement>('[data-testid="map-emergency"]')!
    expect(box.style.maxHeight).toBe("calc(100% - 120px)")
    expect(box.style.overflowY).toBe("auto")
  })
})

describe("switching chats on desktop", () => {
  it("clears the shown result and its map route", () => {
    H.reset.mockReset()
    mount("")
    act(() => H.switchChat!())
    expect(H.reset).toHaveBeenCalledTimes(1)
  })
})
