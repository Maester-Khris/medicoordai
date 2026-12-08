// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, useCallback, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import type { Facility, MapViewState, NearbyFacility } from '../../../../shared/types'

interface LayerProps {
  displayedFacilities: Facility[]
  openIds?: ReadonlySet<string>
  highlightedIds?: ReadonlySet<string>
  focusedId?: string | null
}

const H = vi.hoisted(() => ({
  results: [] as unknown[],
  proxArgs: [] as Array<[string, string, number | null | undefined]>,
  layer: null as unknown,
  layerRenders: 0,
  events: null as null | { click?: (e: { latlng: { lat: number; lng: number } }) => void },
  fitProps: null as unknown,
  map: {
    setView: vi.fn(), flyTo: vi.fn(), fitBounds: vi.fn(), getSize: () => ({ x: 1000, y: 800 }), setZoom: vi.fn(),
    getZoom: () => 13, getBounds: () => ({ contains: () => true }), on: vi.fn(), off: vi.fn(), once: vi.fn(),
  },
}))

vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Marker: (props: { title?: string }) => <div data-testid="pin-marker" data-title={props.title ?? ''} />, Tooltip: () => null, Popup: () => null, TileLayer: () => null, CircleMarker: () => null,
  useMapEvents: (handlers: { click?: (e: { latlng: { lat: number; lng: number } }) => void }) => { H.events = handlers; return null },
  useMap: () => H.map,
}))
vi.mock('./layers/MapFitBounds', () => ({ MapFitBounds: (props: unknown) => { H.fitProps = props; return null } }))
vi.mock('./layers/MapSizeGuard', () => ({ MapSizeGuard: () => null }))
vi.mock('./layers/RoadRouteLayer', () => ({ RoadRouteLayer: () => null }))
vi.mock('./components/FacilityMarkerLayer', () => ({
  FacilityMarkerLayer: (props: unknown) => { H.layer = props; H.layerRenders += 1; return null },
}))
vi.mock('./components/FacilityLegend', () => ({ FacilityLegend: () => null }))
vi.mock('./components/LookupPin', () => ({ LookupPin: () => null }))
vi.mock('../../hooks/useConfig', () => ({ useConfig: () => ({ modes_enabled: ['car'] }) }))
vi.mock('../../hooks/useBreakpoint', () => ({ useBreakpoint: () => false }))
vi.mock('../../hooks/useGeolocation', () => ({
  useGeolocation: () => ({ coords: null, requestOnce: async () => null, setCoords: () => {}, permission: 'prompt' }),
}))
vi.mock('../../hooks/useLookupShown', () => ({ useLookupShown: () => {} }))
vi.mock('../../hooks/useProximitySearch', () => ({
  useProximitySearch: (_anchor: unknown, proximity: string, category: string, maxKm?: number | null) => {
    H.proxArgs.push([proximity, category, maxKm])
    const all = H.results as NearbyFacility[]
    return { results: all.filter(r => category === 'all' || r.category === category), loading: false, error: null }
  },
}))

import { MapPanel } from './MapPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Cat = 'hospital' | 'ambulatory' | 'residential'
const place = (i: number, category: Cat): Facility => ({
  id: `f${i}`, name: `Facility ${i}`, category, source_facility_type: 'x', accepted_severity: ['urgent'],
  address: '1 Main St', lat: 43.65 + i * 0.001, lng: -79.38, wait_minutes: null,
})
const near = (f: Facility, i: number): NearbyFacility => ({
  facility_id: f.id as string, facility_name: f.name, category: f.category, address: f.address, phone: null,
  is_operational: true, distance_m: 100 + i * 10, eta_walk_min: 0, eta_transit_min: 0, eta_drive_min: 0, wait_minutes: null,
})
const FACILITIES: Facility[] = [place(0, 'hospital'), place(1, 'hospital'), place(2, 'ambulatory'), place(3, 'residential')]

function view(over: Partial<MapViewState> = {}): MapViewState {
  return {
    categoryFilter: 'all', openNow: false, open24h: false, openWeekends: false, waitTime: 'all', radius_km: null,
    highlightedIds: [], nearestMode: false, nearestLimit: 3, manualPin: null, selectedFacilityId: null,
    center: null, zoom: null, ...over,
  }
}

let root: Root | null = null
let host: HTMLDivElement
let externalSet: (v: MapViewState) => void = () => {}
const onChange = vi.fn()

// A parent that stores the view like Home does; the handler is stable so memo can hold.
function Harness({ initial }: { initial: MapViewState }) {
  const [v, setV] = useState(initial)
  externalSet = setV
  const handle = useCallback((next: MapViewState) => { onChange(next); setV(next) }, [])
  return <MemoryRouter><MapPanel facilities={FACILITIES} facilitiesLoading={false} mapView={v} onMapViewChange={handle} /></MemoryRouter>
}

function mountControlled(initial: MapViewState, search = ''): void {
  window.history.replaceState({}, '', `/app${search}`)
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<Harness initial={initial} />))
}
function mountUncontrolled(): void {
  window.history.replaceState({}, '', '/app')
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<MemoryRouter><MapPanel facilities={FACILITIES} facilitiesLoading={false} /></MemoryRouter>))
}
const buttons = () => Array.from(host.querySelectorAll('button'))
const chip = (label: string) => buttons().find(b => new RegExp(`^${label}( \\(\\d+\\))?$`).test((b.textContent ?? '').trim()))!
const click = (b: HTMLElement) => act(() => b.click())
const layer = () => H.layer as LayerProps
const toggle = () => host.querySelector('[data-testid="proximity-toggle"]') as HTMLElement

beforeEach(() => {
  H.results = []; H.proxArgs = []; H.layer = null; H.layerRenders = 0; H.fitProps = null
  H.map.setView.mockReset(); H.map.flyTo.mockReset(); onChange.mockReset()
})
afterEach(() => {
  act(() => root?.unmount())
  root = null
  host.remove()
})

describe('MapPanel controlled by mapView', () => {
  it('controlled_view_drives_filters_and_distance_label_shows_custom_5_km', () => {
    mountControlled(view({ categoryFilter: 'hospital', radius_km: 5 }))
    // 5 km is no preset: the search runs at the preset that covers it (10 km) and is cut at 5 km by the hook.
    expect(H.proxArgs.at(-1)).toEqual(['10 km', 'hospital', 5])
    expect(toggle().textContent).toContain('Dist: 5 km')
    expect(layer().displayedFacilities.map(f => f.category)).toEqual(['hospital', 'hospital'])
  })

  it('a preset radius is not treated as custom', () => {
    mountControlled(view({ radius_km: 25 }))
    expect(H.proxArgs.at(-1)).toEqual(['25 km', 'all', null])
    expect(toggle().textContent).toContain('Dist: 25 km')
  })

  it('edits go through onMapViewChange and keep every other field', () => {
    mountControlled(view({ radius_km: 5, highlightedIds: ['f0'] }))
    click(chip('Community care'))
    expect(onChange).toHaveBeenCalledTimes(1)
    expect(onChange).toHaveBeenCalledWith(view({ radius_km: 5, highlightedIds: ['f0'], categoryFilter: 'ambulatory' }))
    expect(layer().displayedFacilities.map(f => f.category)).toEqual(['ambulatory'])
  })

  it('the distance dropdown writes radius_km and All distances writes null', () => {
    mountControlled(view({ radius_km: 5 }))
    click(toggle())
    click(buttons().find(b => (b.textContent ?? '').trim() === '25 km')!)
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ radius_km: 25 }))
    click(toggle())
    click(buttons().find(b => (b.textContent ?? '').trim() === 'All distances')!)
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ radius_km: null }))
  })

  it('hours filters are written to the view', () => {
    mountControlled(view())
    click(buttons().find(b => (b.textContent ?? '').includes('Open Now'))!)
    expect(onChange).toHaveBeenLastCalledWith(expect.objectContaining({ openNow: true }))
  })

  it('passes highlighted ids and the selected facility to the marker layer', () => {
    mountControlled(view({ highlightedIds: ['f0', 'f1'], selectedFacilityId: 'f1' }))
    expect(Array.from(layer().highlightedIds ?? [])).toEqual(['f0', 'f1'])
    expect(layer().focusedId).toBe('f1')
  })

  it('tells MapFitBounds to keep a view that was moved by a plan or restored', () => {
    mountControlled(view())
    expect((H.fitProps as { keepView?: boolean }).keepView).toBeFalsy()
    act(() => externalSet(view({ center: [43.7, -79.4], zoom: 14 })))
    expect((H.fitProps as { keepView?: boolean }).keepView).toBe(true)
  })

  it('center_view flies the map to the new centre and does nothing while the centre is null', () => {
    mountControlled(view())
    expect(H.map.flyTo).not.toHaveBeenCalled()
    expect(H.map.setView).not.toHaveBeenCalled()
    act(() => externalSet(view({ center: [43.7, -79.4], zoom: 14 })))
    expect(H.map.flyTo).toHaveBeenCalledWith([43.7, -79.4], 14, expect.anything())
  })

  it('a plan that sets the radius leaves the nearest view of a lookup arrival', () => {
    H.results = FACILITIES.map(near)
    mountControlled(view(), '?lat=43.6500&lng=-79.3800')
    expect(layer().openIds).toBeDefined() // lookup arrivals open on the nearest few places
    act(() => externalSet(view({ radius_km: 5 })))
    expect(layer().openIds).toBeUndefined()
  })

  it('no_marker_rebuild_on_unrelated_input_change', () => {
    const stable = view()
    const handler = vi.fn()
    let bump: () => void = () => {}
    function Parent() {
      const [typed, setTyped] = useState('')
      bump = () => setTyped(t => t + 'a')
      return (
        <MemoryRouter>
          <span>{typed}</span>
          <MapPanel facilities={FACILITIES} facilitiesLoading={false} mapView={stable} onMapViewChange={handler} />
        </MemoryRouter>
      )
    }
    window.history.replaceState({}, '', '/app')
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    act(() => root!.render(<Parent />))
    const before = H.layerRenders
    act(() => bump())
    act(() => bump())
    expect(H.layerRenders).toBe(before)
  })
})

describe('MapPanel uncontrolled', () => {
  it('panel_uncontrolled_behaves_as_before: filters work with no view props', () => {
    mountUncontrolled()
    click(chip('Hospital'))
    expect(layer().displayedFacilities.map(f => f.category)).toEqual(['hospital', 'hospital'])
    expect(layer().highlightedIds === undefined || layer().highlightedIds!.size === 0).toBe(true)
    expect((H.fitProps as { keepView?: boolean }).keepView).toBeFalsy()
    expect(onChange).not.toHaveBeenCalled()
  })

  it('badge_counts_what_is_drawn_when_open_now_or_a_radius_is_on', () => {
    mountControlled(view({ openNow: true }))
    expect(host.textContent).toMatch(/OF 4 SHOWN/)
    expect(host.textContent).not.toContain('FACILITIES ACTIVE')
    act(() => root?.unmount()); host.remove()
    mountControlled(view({ radius_km: 5 }))
    expect(host.textContent).toMatch(/OF 4 SHOWN/)
    act(() => root?.unmount()); host.remove()
    mountControlled(view())
    expect(host.textContent).toContain('4 FACILITIES ACTIVE')
  })

  it('the_manual_pin_marker_has_an_accessible_name', () => {
    mountControlled(view())
    act(() => H.events!.click!({ latlng: { lat: 43.65, lng: -79.38 } }))
    const titles = Array.from(host.querySelectorAll('[data-testid="pin-marker"]')).map(m => m.getAttribute('data-title'))
    expect(titles).toContain('Search anchor')
  })
})
