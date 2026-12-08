import { useCallback, useRef } from "react"
import type { RoutesResponse, TravelModeKey, TriageResult, TriageUIState } from "../../../shared/types"
import { getConfig } from "../lib/config"
import { postModeChanged, postRouteDrawn } from "../lib/guestEvents"
import { fetchRoutes } from "../lib/routesClient"
import { useChatStateStore, type ChatStateStore } from "./useChatStateStore"
import { applyRoutes, candidateIds, mergeRoutes, promoteFacility } from "../lib/triageRoutes"

const DEFAULT_MODE: TravelModeKey = "car"

const DEFAULT_STATE: TriageUIState = {
  active: false,
  sessionId: null,
  severity: null,
  reasoning: null,
  recommendedFacility: null,
  nearbyFacilities: [],
  userCoords: null,
  routes: [],
  recommendedFacilityId: null,
  roadGeometry: null,
  travelMode: DEFAULT_MODE,
  routeLoading: false,
}

function cacheKey(mode: TravelModeKey, ids: string[]): string {
  return `${mode}:${ids.join(",")}`
}

export function useTriageState(shared?: ChatStateStore) {
  const own = useChatStateStore("off")
  const store = shared ?? own
  const storeRef = useRef(store)
  storeRef.current = store
  // Per chat: the cache, the request counter and the session id the events are credited to.
  const cacheRef = useRef(new Map<string, Map<string, RoutesResponse>>())
  // Bumped on every new request of a chat: an answer whose number is no longer current is dropped.
  const requestRef = useRef(new Map<string, number>())
  const sessionRef = useRef(new Map<string, string | null>())

  const bump = useCallback((owner: string) => {
    const n = (requestRef.current.get(owner) ?? 0) + 1
    requestRef.current.set(owner, n)
    return n
  }, [])
  const isCurrent = (owner: string, id: number) => requestRef.current.get(owner) === id
  const cacheOf = useCallback((owner: string) => {
    let c = cacheRef.current.get(owner)
    if (!c) { c = new Map(); cacheRef.current.set(owner, c) }
    return c
  }, [])
  // The answer is written to the chat that asked, whichever chat is on screen now.
  const stateOf = (owner: string): TriageUIState => storeRef.current.read(owner).triage
  const commit = useCallback((owner: string, next: TriageUIState) => {
    storeRef.current.write(owner, { triage: next })
  }, [])

  const reset = useCallback(() => {
    const owner = storeRef.current.activeId
    bump(owner)
    cacheRef.current.set(owner, new Map())
    sessionRef.current.set(owner, null)
    commit(owner, DEFAULT_STATE)
  }, [bump, commit])

  const applyTriageResult = useCallback(async (
    result: TriageResult,
    userCoords: { lat: number; lng: number } | null,
    sessionId?: string | null,
  ) => {
    const resolvedSessionId = sessionId ?? null
    const owner = storeRef.current.ownerOf(resolvedSessionId ?? storeRef.current.activeId)
    const requestId = bump(owner)
    cacheRef.current.set(owner, new Map())
    sessionRef.current.set(owner, resolvedSessionId)

    if (!result.recommended_facility) {
      commit(owner, {
        ...DEFAULT_STATE,
        active: true,
        sessionId: resolvedSessionId,
        severity: result.severity,
        reasoning: result.reasoning,
        nearbyFacilities: result.nearby_facilities,
        userCoords,
      })
      return
    }

    const base: TriageUIState = {
      ...DEFAULT_STATE,
      active: true,
      sessionId: resolvedSessionId,
      severity: result.severity,
      reasoning: result.reasoning,
      recommendedFacility: result.recommended_facility,
      nearbyFacilities: result.nearby_facilities,
      userCoords,
      recommendedFacilityId: result.recommended_facility.id,
      routeLoading: userCoords !== null,
    }
    commit(owner, base)
    if (!userCoords) return

    // Limit initial routing requests up front to save provider quota and reduce guest wait times.
    const upFront = (await getConfig()).routes_up_front ?? 1
    if (!isCurrent(owner, requestId)) return

    const ids = candidateIds(base, upFront)
    const response = await fetchRoutes(userCoords, ids, DEFAULT_MODE, result.severity)
    if (!isCurrent(owner, requestId)) return
    if (!response) {
      commit(owner, { ...stateOf(owner), routeLoading: false })
      return
    }
    cacheOf(owner).set(cacheKey(DEFAULT_MODE, ids), response)
    const next = applyRoutes(stateOf(owner), DEFAULT_MODE, response)
    commit(owner, next)
    // Only real road geometry counts as "route drawn"; the straight-line fallback does not.
    if (next.roadGeometry && sessionId) void postRouteDrawn(sessionId, DEFAULT_MODE)
  }, [bump, commit, cacheOf])

  const changeMode = useCallback(async (mode: TravelModeKey) => {
    const owner = storeRef.current.activeId
    const current = stateOf(owner)
    if (!current.active || !current.userCoords || !current.recommendedFacility) return
    if (current.routeLoading) return
    // Same mode with routes already shown: nothing to do. Same mode without routes: a retry.
    if (mode === current.travelMode && current.routes.length > 0) return

    const requestId = bump(owner)
    const startedAt = performance.now()
    commit(owner, { ...current, routeLoading: true })

    const upFront = (await getConfig()).routes_up_front ?? 1
    if (!isCurrent(owner, requestId)) return

    const active = stateOf(owner)
    if (!active.active || !active.userCoords || !active.recommendedFacility) return

    // With one route up front, route only the visible facility to save requests; otherwise route candidate batch.
    const ids = upFront <= 1
      ? [active.recommendedFacility.id]
      : candidateIds(active, upFront)

    const key = cacheKey(mode, ids)
    const cached = cacheOf(owner).get(key)
    if (cached) {
      commit(owner, applyRoutes(active, mode, cached))
      return
    }

    const response = await fetchRoutes(active.userCoords, ids, mode, active.severity)
    if (!isCurrent(owner, requestId)) return
    if (!response) {
      // Keep the previous mode and its route on screen.
      commit(owner, { ...stateOf(owner), routeLoading: false })
      return
    }
    cacheOf(owner).set(key, response)
    const next = applyRoutes(stateOf(owner), mode, response)
    commit(owner, next)

    const sessionId = sessionRef.current.get(owner) ?? null
    if (!sessionId || !next.roadGeometry) return
    // Measured on the next animation frame, after React has rendered and the map layer has redrawn.
    requestAnimationFrame(() => {
      void postModeChanged(sessionId, mode, performance.now() - startedAt)
      void postRouteDrawn(sessionId, mode)
    })
  }, [bump, commit, cacheOf])

  const selectFacility = useCallback(async (facilityId: string) => {
    const owner = storeRef.current.activeId
    const current = stateOf(owner)
    if (!current.active || current.routeLoading) return
    const route = current.routes.find(r => r.facilityId === facilityId)
    // If route already in state (even with null geometry), promote immediately without network call.
    if (route) {
      commit(owner, promoteFacility(current, facilityId))
      return
    }
    if (!current.userCoords) return
    const requestId = bump(owner)
    commit(owner, { ...current, routeLoading: true })

    // Fetch routing on demand for the chosen alternative facility since it was deferred up front.
    const response = await fetchRoutes(
      current.userCoords,
      [facilityId],
      current.travelMode,
      current.severity,
    )
    if (!isCurrent(owner, requestId)) return
    if (!response) {
      commit(owner, { ...stateOf(owner), routeLoading: false })
      return
    }
    cacheOf(owner).set(cacheKey(current.travelMode, [facilityId]), response)
    commit(owner, promoteFacility(mergeRoutes(stateOf(owner), response), facilityId))
  }, [bump, commit, cacheOf])

  return { triage: store.active.triage, applyTriageResult, changeMode, selectFacility, reset }
}
