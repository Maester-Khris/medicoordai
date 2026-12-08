// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'

const H = vi.hoisted(() => ({
  map: { setView: vi.fn(), fitBounds: vi.fn() },
  triage: { active: false, userCoords: null, candidates: [] as unknown[] },
}))
vi.mock('react-leaflet', () => ({ useMap: () => H.map }))
vi.mock('../context/MapContext', () => ({ useMapContext: () => ({ activeTriage: H.triage }) }))

import { MapFitBounds } from './MapFitBounds'
import { cnTowerPos } from '../config/constants'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root
beforeEach(() => { H.map.setView.mockReset(); H.map.fitBounds.mockReset(); root = createRoot(document.createElement('div')) })
afterEach(() => act(() => root.unmount()))

describe('MapFitBounds', () => {
  it('still snaps to the CN Tower once on arrival when no triage is active', () => {
    act(() => root.render(<MapFitBounds />))
    expect(H.map.setView).toHaveBeenCalledTimes(1)
    expect(H.map.setView).toHaveBeenCalledWith(cnTowerPos, 12)
    act(() => root.render(<MapFitBounds />))
    expect(H.map.setView).toHaveBeenCalledTimes(1)
  })

  it('does not snap home when the view is kept (a restored or planned view)', () => {
    act(() => root.render(<MapFitBounds keepView />))
    expect(H.map.setView).not.toHaveBeenCalled()
  })

  it('mapfitbounds_does_not_snap_to_cn_tower_after_a_plan', () => {
    act(() => root.render(<MapFitBounds />))
    expect(H.map.setView).toHaveBeenCalledTimes(1)
    // A plan moves the view: the panel now says keepView, and nothing pulls the map back to the CN Tower.
    act(() => root.render(<MapFitBounds keepView />))
    act(() => root.render(<MapFitBounds keepView />))
    expect(H.map.setView).toHaveBeenCalledTimes(1)
  })
})
