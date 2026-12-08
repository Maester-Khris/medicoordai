// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import type { MapViewState, RoutesResponse, TriageResult } from "../../../shared/types"
import { defaultMapView } from "../lib/mapView"
import { useChatStateStore, DRAFT_CHAT_ID } from "./useChatStateStore"
import { useTriageState } from "./useTriageState"

const H = vi.hoisted(() => ({ pending: [] as Array<(r: RoutesResponse | null) => void> }))

vi.mock("../lib/config", () => ({ getConfig: async () => ({ routes_up_front: 1 }) }))
vi.mock("../lib/guestEvents", () => ({ postModeChanged: vi.fn(), postRouteDrawn: vi.fn() }))
vi.mock("../lib/routesClient", () => ({
  fetchRoutes: () => new Promise<RoutesResponse | null>(resolve => { H.pending.push(resolve) }),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACILITY = { id: "f-1", name: "F", lat: 43.6, lng: -79.3 }
const result = (severity: string): TriageResult => ({
  severity, reasoning: "r", recommended_facility: FACILITY, nearby_facilities: [],
} as unknown as TriageResult)
const COORDS = { lat: 43.65, lng: -79.38 }
const view = (over: Partial<MapViewState> = {}): MapViewState => ({ ...defaultMapView(), ...over })

type Api = { store: ReturnType<typeof useChatStateStore>; triage: ReturnType<typeof useTriageState> }
let api: Api
let root: Root | null = null

function mount(mode: "off" | "enforce"): void {
  function Probe() {
    const store = useChatStateStore(mode)
    const triage = useTriageState(store)
    api = { store, triage }
    return null
  }
  root = createRoot(document.createElement("div"))
  act(() => root!.render(<Probe />))
}

beforeEach(() => { H.pending = [] })
afterEach(() => { act(() => root?.unmount()); root = null })

describe("useChatStateStore", () => {
  it("starts on the draft chat with an empty slot", () => {
    mount("enforce")
    expect(api.store.activeId).toBe(DRAFT_CHAT_ID)
    expect(api.store.read(DRAFT_CHAT_ID).triage.active).toBe(false)
    expect(api.store.read(DRAFT_CHAT_ID).mapView).toEqual(defaultMapView())
  })

  it("off_mode_switch_resets_like_today: one shared slot, the reset clears the result", async () => {
    mount("off")
    await act(async () => { await api.triage.applyTriageResult(result("urgent"), null, "a") })
    expect(api.triage.triage.active).toBe(true)
    act(() => api.store.activate("b"))
    expect(api.store.activeId).toBe(DRAFT_CHAT_ID) // no per-chat slots when restore is off
    act(() => api.triage.reset())
    expect(api.triage.triage.active).toBe(false)
  })

  it("off mode drops a late route answer after a reset", async () => {
    mount("off")
    await act(async () => { void api.triage.applyTriageResult(result("urgent"), COORDS, "a") })
    act(() => api.triage.reset())
    await act(async () => { H.pending.forEach(r => r(null)) })
    expect(api.triage.triage.active).toBe(false)
  })

  it("enforce_restores_triage_selection_filters_undo_per_chat", async () => {
    mount("enforce")
    act(() => api.store.activate("a"))
    await act(async () => { await api.triage.applyTriageResult(result("urgent"), null, "a") })
    act(() => api.store.write("a", { mapView: view({ categoryFilter: "hospital", radius_km: 5, selectedFacilityId: "f-1" }) }))
    act(() => api.store.activate("b"))
    expect(api.triage.triage.active).toBe(false)
    expect(api.store.active.mapView).toEqual(defaultMapView())
    act(() => api.store.activate("a"))
    expect(api.triage.triage.active).toBe(true)
    expect(api.triage.triage.sessionId).toBe("a")
    expect(api.store.active.mapView).toMatchObject({ categoryFilter: "hospital", radius_km: 5, selectedFacilityId: "f-1" })
  })

  it("route_response_for_chat_a_after_switch_updates_chat_a_only", async () => {
    mount("enforce")
    act(() => api.store.activate("a"))
    await act(async () => { void api.triage.applyTriageResult(result("urgent"), COORDS, "a") })
    expect(api.store.read("a").triage.routeLoading).toBe(true)
    act(() => api.store.activate("b"))
    await act(async () => { H.pending.forEach(r => r(null)) })
    expect(api.store.read("a").triage.routeLoading).toBe(false)
    expect(api.store.read("a").triage.active).toBe(true)
    expect(api.triage.triage.active).toBe(false) // chat b is on screen and untouched
  })

  it("draft_promotes_to_new_session_id", () => {
    mount("enforce")
    act(() => api.store.write(DRAFT_CHAT_ID, { mapView: view({ openNow: true }) }))
    act(() => api.store.promote("s-1"))
    expect(api.store.activeId).toBe("s-1")
    expect(api.store.active.mapView.openNow).toBe(true)
    expect(api.store.read(DRAFT_CHAT_ID).mapView.openNow).toBe(false)
  })

  it("a new draft starts empty after chats existed", () => {
    mount("enforce")
    act(() => api.store.write(DRAFT_CHAT_ID, { mapView: view({ openNow: true }) }))
    act(() => api.store.promote("s-1"))
    act(() => api.store.activate(DRAFT_CHAT_ID))
    expect(api.store.active.mapView.openNow).toBe(false)
  })

  it("start_draft_discards_the_map_state_of_a_draft_that_was_never_sent", () => {
    mount("enforce")
    act(() => api.store.write(DRAFT_CHAT_ID, { mapView: view({ openNow: true, categoryFilter: "hospital", selectedFacilityId: "f-1" }) }))
    act(() => api.store.startDraft())
    expect(api.store.activeId).toBe(DRAFT_CHAT_ID)
    expect(api.store.active.mapView).toEqual(defaultMapView())
    expect(api.store.active.undoSnapshot).toBeNull()
  })

  it("start_draft_leaves_other_chats_untouched", () => {
    mount("enforce")
    act(() => api.store.write(DRAFT_CHAT_ID, { mapView: view({ openNow: true }) }))
    act(() => api.store.promote("s-1"))
    act(() => api.store.startDraft())
    expect(api.store.read("s-1").mapView.openNow).toBe(true)
    expect(api.store.active.mapView.openNow).toBe(false)
  })

  it("reload_clears_store_while_messages_reload: a fresh mount has no slots", () => {
    mount("enforce")
    act(() => api.store.write(DRAFT_CHAT_ID, { mapView: view({ openNow: true }) }))
    act(() => root!.unmount())
    mount("enforce")
    expect(api.store.active.mapView.openNow).toBe(false)
  })

  it("nothing_written_to_url_or_storage", async () => {
    const push = vi.spyOn(window.history, "pushState")
    const replace = vi.spyOn(window.history, "replaceState")
    const local = vi.spyOn(Storage.prototype, "setItem")
    mount("enforce")
    act(() => api.store.activate("a"))
    await act(async () => { await api.triage.applyTriageResult(result("urgent"), null, "a") })
    act(() => api.store.write("a", { mapView: view({ radius_km: 3 }) }))
    act(() => api.store.activate("b"))
    act(() => api.store.promote("s-2"))
    expect(push).not.toHaveBeenCalled()
    expect(replace).not.toHaveBeenCalled()
    expect(local).not.toHaveBeenCalled()
    push.mockRestore(); replace.mockRestore(); local.mockRestore()
  })
})
