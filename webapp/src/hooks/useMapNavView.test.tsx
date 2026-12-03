// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { MapNavMode } from '@shared/types'

const H = vi.hoisted(() => ({ mode: 'off' as MapNavMode }))
vi.mock('../lib/apiClient', () => ({ apiFetch: vi.fn() }))
vi.mock('./useConfig', () => ({
  useConfig: () => ({ map_nav_mode: H.mode, downtown_fallback: { lat: 43.65, lng: -79.38 } }),
}))

import { useMapNavView } from './useMapNavView'
import { defaultMapView } from '../lib/mapView'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let api: ReturnType<typeof useMapNavView>

function Probe({ sessionId }: { sessionId: string }): null {
  api = useMapNavView({ facilities: [], userCoords: null, sessionId })
  return null
}
function mount(mode: MapNavMode, sessionId = 's1'): void {
  H.mode = mode
  root = createRoot(document.createElement('div'))
  act(() => root!.render(<Probe sessionId={sessionId} />))
}
afterEach(() => { act(() => root?.unmount()); root = null })

describe('useMapNavView', () => {
  it('off: the bar and the controlled view are both off', () => {
    mount('off')
    expect(api.showBar).toBe(false)
    expect(api.mapView).toBeUndefined()
    expect(api.onMapViewChange).toBeUndefined()
  })

  it('shadow: the bar shows but the map is not controlled, so nothing can move', () => {
    mount('shadow')
    expect(api.showBar).toBe(true)
    expect(api.mapView).toBeUndefined()
  })

  it('enforce: the bar shows and the map is controlled by one view that starts at the defaults', () => {
    mount('enforce')
    expect(api.showBar).toBe(true)
    expect(api.mapView).toEqual(defaultMapView())
    expect(api.onMapViewChange).toBeDefined()
  })

  it('exposes the mode the bar needs', () => {
    mount('shadow')
    expect(api.mode).toBe('shadow')
  })
})
