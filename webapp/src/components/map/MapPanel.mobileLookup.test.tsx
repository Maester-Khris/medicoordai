// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import type { Facility, NearbyFacility } from '../../../../shared/types'

interface LayerProps { displayedFacilities: Facility[]; openIds?: ReadonlySet<string> }
const H = vi.hoisted(() => ({ results: [] as unknown[], layer: null as unknown, loading: false }))

vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Marker: () => null, Tooltip: () => null, Popup: () => null, CircleMarker: () => null,
  TileLayer: ({ attribution }: { attribution?: string }) => <div data-testid="tile-attribution" dangerouslySetInnerHTML={{ __html: attribution ?? '' }} />,
  useMapEvents: () => null,
  useMap: () => ({
    setView: () => {}, fitBounds: () => {}, getSize: () => ({ x: 1000, y: 800 }), setZoom: () => {}, getZoom: () => 13,
    getBounds: () => ({ contains: () => true }), on: () => {}, off: () => {}, once: () => {}, flyTo: () => {},
  }),
}))
vi.mock('./layers/MapFitBounds', () => ({ MapFitBounds: () => null }))
vi.mock('./layers/MapSizeGuard', () => ({ MapSizeGuard: () => null }))
vi.mock('./layers/RoadRouteLayer', () => ({ RoadRouteLayer: () => null }))
vi.mock('./components/FacilityMarkerLayer', () => ({
  FacilityMarkerLayer: (props: unknown) => { H.layer = props; return null },
}))
vi.mock('./components/FacilityLegend', () => ({ FacilityLegend: () => null }))
vi.mock('./components/LookupPin', () => ({ LookupPin: () => <div data-testid="lookup-pin" /> }))
vi.mock('../../hooks/useConfig', () => ({ useConfig: () => ({ modes_enabled: ['car'] }) }))
vi.mock('../../hooks/useBreakpoint', () => ({ useBreakpoint: () => true }))
vi.mock('../../hooks/useGeolocation', () => ({
  useGeolocation: () => ({ coords: null, requestOnce: async () => null, setCoords: () => {}, permission: 'prompt' }),
}))
vi.mock('../../hooks/useLookupShown', () => ({ useLookupShown: () => {} }))
vi.mock('../../hooks/useProximitySearch', () => ({
  useProximitySearch: (_a: unknown, _p: string, category: string) => ({
    results: (H.results as NearbyFacility[]).filter(r => category === 'all' || r.category === category),
    loading: H.loading, error: null,
  }),
}))

import { MapPanel } from './MapPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACILITIES: Facility[] = Array.from({ length: 8 }, (_, i) => ({
  id: `f${i}`, name: `Facility ${i}`, category: 'ambulatory', source_facility_type: 'x', accepted_severity: ['urgent'],
  address: '1 Main St', lat: 43.65 + i * 0.001, lng: -79.38, wait_minutes: null,
}))

let root: Root | null = null
let host: HTMLDivElement
const onNearestPlaces = vi.fn()
function mount(search: string): void {
  window.history.replaceState({}, '', `/app${search}`)
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<MemoryRouter><MapPanel facilities={FACILITIES} facilitiesLoading={false} onNearestPlaces={onNearestPlaces} /></MemoryRouter>))
}
const layer = () => H.layer as LayerProps

beforeEach(() => {
  H.results = FACILITIES.map((f, i): NearbyFacility => ({
    facility_id: f.id as string, facility_name: f.name, category: f.category, address: f.address, phone: null,
    is_operational: true, distance_m: 100 + i * 10, eta_walk_min: 0, eta_transit_min: 0, eta_drive_min: 0, wait_minutes: null,
  }))
})
afterEach(() => { H.loading = false; act(() => root?.unmount()); host.remove(); root = null; window.history.replaceState({}, '', '/') })

describe('lookup arrival on a small screen', () => {
  it('shows the 3 nearest, the searched-location pin and Show more nearby', () => {
    mount('?lat=43.6500&lng=-79.3800')
    expect(layer().displayedFacilities.map(f => f.id)).toEqual(['f0', 'f1', 'f2'])
    expect(host.querySelector('[data-testid="lookup-pin"]')).not.toBeNull()
    expect(host.textContent).toContain('Show more nearby (5)')
    expect(host.textContent).toContain('All (3)')
  })

  it('opens only the nearest popup on arrival', () => {
    mount('?lat=43.6500&lng=-79.3800')
    expect([...layer().openIds!]).toEqual(['f0'])
  })

  it('leaves a visit without a lookup unchanged', () => {
    mount('')
    expect(layer().displayedFacilities).toHaveLength(8)
    expect(layer().openIds).toBeUndefined()
    expect(host.textContent).not.toContain('Show more nearby')
  })

  it('reports the shown places for the Facilities list, and null outside the nearest view', () => {
    mount('?lat=43.6500&lng=-79.3800')
    expect(onNearestPlaces).toHaveBeenLastCalledWith(['f0', 'f1', 'f2'])
    act(() => root?.unmount()); host.remove(); onNearestPlaces.mockClear()
    mount('')
    expect(onNearestPlaces).toHaveBeenLastCalledWith(null)
  })

  it('keeps the last list while a new search is loading, instead of going back to every facility', () => {
    mount('?lat=43.6500&lng=-79.3800')
    onNearestPlaces.mockClear()
    H.loading = true
    act(() => Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'Community care')!.click())
    expect(onNearestPlaces).not.toHaveBeenCalled()
  })
})

describe('map credit line (D5)', () => {
  it('credits Geoapify with a link next to the routes, alongside OpenStreetMap and CARTO', () => {
    mount('')
    const credit = host.querySelector('[data-testid="tile-attribution"]')!
    const geoapify = Array.from(credit.querySelectorAll('a')).find(a => a.textContent?.includes('Geoapify'))
    expect(credit.textContent).toContain('Powered by Geoapify')
    expect(geoapify?.getAttribute('href')).toBe('https://www.geoapify.com/')
    expect(credit.textContent).toContain('OpenStreetMap')
    expect(credit.textContent).toContain('CARTO')
  })
})
