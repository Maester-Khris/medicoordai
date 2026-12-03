import { useCallback, useMemo, useRef } from 'react'
import type { Facility, MapNavMode, MapViewState } from '../../../shared/types'
import type { MapPlanOrigins } from '../lib/mapNavRun'
import type { LatLng } from '../lib/distance'
import { useConfig } from './useConfig'
import { useChatStateStore, type ChatStateStore } from './useChatStateStore'
import { useMapNav, type UseMapNavResult } from './useMapNav'

interface UseMapNavViewArgs {
  facilities: readonly Facility[]
  userCoords: LatLng | null
  /** Changes when the visitor switches to another chat: a pending plan for the old chat is dropped. */
  sessionId: string
  /** Shared per-chat store; without one the view lives in a single slot, as before. */
  store?: ChatStateStore
}

interface UseMapNavViewResult {
  mode: MapNavMode
  /** The input bar shows in shadow (it logs on the server, changes nothing) and enforce. */
  showBar: boolean
  nav: UseMapNavResult
  /** Passed to MapPanel only in enforce: in off and shadow the panel keeps its own state, as before. */
  mapView: MapViewState | undefined
  onMapViewChange: ((view: MapViewState) => void) | undefined
}

// Home and MobileLayout share this wiring: one map view, one map-nav hook, one place that reads the flag.
export function useMapNavView({ facilities, userCoords, sessionId, store: shared }: UseMapNavViewArgs): UseMapNavViewResult {
  const config = useConfig()
  const mode = config.map_nav_mode
  const own = useChatStateStore('off')
  const store = shared ?? own
  const storeRef = useRef(store)
  storeRef.current = store
  const view = store.active.mapView
  const setView = useCallback((next: MapViewState) => {
    storeRef.current.write(storeRef.current.activeId, { mapView: next })
  }, [])
  const origins = useMemo<MapPlanOrigins>(
    () => ({ user: userCoords, anchor: null, downtown: config.downtown_fallback }),
    [userCoords, config.downtown_fallback],
  )
  const nav = useMapNav({ facilities, view, setView, origins, sessionId, mode, restoreUndo: config.chat_restore_mode === 'enforce' })
  const controlled = mode === 'enforce'
  return {
    mode,
    showBar: mode !== 'off',
    nav,
    mapView: controlled ? view : undefined,
    onMapViewChange: controlled ? setView : undefined,
  }
}
