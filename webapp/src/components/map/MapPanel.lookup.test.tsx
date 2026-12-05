// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter } from 'react-router-dom'
import type { Facility, NearbyFacility } from '../../../../shared/types'

interface LayerProps { displayedFacilities: Facility[]; openIds?: ReadonlySet<string> }

const H = vi.hoisted(() => ({
  isMobile: false,
  results: [] as unknown[],
  categories: [] as string[],
  layer: null as unknown,
  loading: false,
}))

vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  Marker: () => null, Tooltip: () => null, Popup: () => null, TileLayer: () => null, CircleMarker: () => null,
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
vi.mock('../../hooks/useBreakpoint', () => ({ useBreakpoint: () => H.isMobile }))
vi.mock('../../hooks/useGeolocation', () => ({
  useGeolocation: () => ({ coords: null, requestOnce: async () => null, setCoords: () => {}, permission: 'prompt' }),
}))
vi.mock('../../hooks/useLookupShown', () => ({ useLookupShown: () => {} }))
vi.mock('../../hooks/useProximitySearch', () => ({
  useProximitySearch: (_anchor: unknown, _proximity: string, category: string) => {
    H.categories.push(category)
    const all = H.results as NearbyFacility[]
    // Like the API: filters by type first, then returns at most 50, nearest first.
    return { results: H.loading ? [] : all.filter(r => category === 'all' || r.category === category).slice(0, 50), loading: H.loading, error: null }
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
// 60 residential places closer than 6 hospitals: the hospitals fall outside the 50 nearest of all types.
const FACILITIES: Facility[] = [
  ...Array.from({ length: 60 }, (_, i) => place(i, 'residential')),
  ...Array.from({ length: 6 }, (_, i) => place(60 + i, 'hospital')),
]

let root: Root | null = null
let host: HTMLDivElement

function mount(search = '?lat=43.6500&lng=-79.3800', facilities = FACILITIES, facilitiesLoading = false): void {
  window.history.replaceState({}, '', `/app${search}`)
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(
    <MemoryRouter>
      <MapPanel facilities={facilities} facilitiesLoading={facilitiesLoading} />
    </MemoryRouter>,
  ))
}
const buttons = () => Array.from(host.querySelectorAll('button'))
const chip = (label: string) => buttons().find(b => new RegExp(`^${label}( \\(\\d+\\))?$`).test((b.textContent ?? '').trim()))!
const click = (b: HTMLElement) => act(() => b.click())
const showMore = () => click(buttons().find(b => /^Show (more|all|50)/.test(b.textContent ?? ''))!)
const layer = () => H.layer as LayerProps
const shownIds = () => layer().displayedFacilities.map(f => f.id)
const text = () => host.textContent ?? ''

beforeEach(() => {
  H.isMobile = false
  H.results = FACILITIES.map(near)
  H.categories = []
  H.loading = false
})
afterEach(() => { act(() => root?.unmount()); host.remove(); root = null; window.history.replaceState({}, '', '/') })

describe('lookup arrival on desktop', () => {
  it('numbers only the selected chip, with the count of places drawn', () => {
    mount()
    expect(layer().displayedFacilities).toHaveLength(3)
    expect(chip('All').textContent?.trim()).toBe('All (3)')
    expect(chip('Hospital').textContent?.trim()).toBe('Hospital')
    expect(chip('Community care').textContent?.trim()).toBe('Community care')
    expect(chip('Residential').textContent?.trim()).toBe('Residential')
  })

  it('searches by the chosen type, so hospitals beyond the 50 nearest places are found', () => {
    mount()
    click(chip('Hospital'))
    expect(H.categories.at(-1)).toBe('hospital')
    expect(shownIds()).toEqual(['f60', 'f61', 'f62'])
    expect(chip('Hospital').textContent?.trim()).toBe('Hospital (3)')
    expect(chip('All').textContent?.trim()).toBe('All')
    expect(text()).toContain('3 nearest hospitals within 2 km')
  })

  it('hides the distance dropdown and counts the drawn places in the top-right label', () => {
    mount()
    expect(host.querySelector('[data-testid="proximity-toggle"]')).toBeNull()
    expect(text()).toContain('3 OF 66 SHOWN')
    expect(text()).not.toContain('FACILITIES ACTIVE')
  })

  it('opens only the nearest popup', () => {
    mount()
    expect([...layer().openIds!]).toEqual(['f0'])
  })

  it('says 50 nearest, not all, when the last step reaches the result limit', () => {
    mount()
    showMore(); showMore()
    expect(buttons().some(b => b.textContent === 'Show 50 nearest within 10 km')).toBe(true)
    showMore()
    expect(text()).toContain('50 nearest within 10 km')
    expect(chip('All').textContent?.trim()).toBe('All (50)')
    expect(chip('Hospital').textContent?.trim()).toBe('Hospital')
    expect(text()).toContain('50 OF 66 SHOWN')
    expect(host.querySelector('[data-testid="proximity-toggle"]')).not.toBeNull()
  })

  it('does not claim there are none when hours or wait filters empty a capped result', () => {
    // No facility has hours, so use a wait filter stand-in: none of the 50 results is a known facility.
    mount('?lat=43.6500&lng=-79.3800', [place(999, 'hospital')])
    expect(layer().displayedFacilities).toHaveLength(0)
    expect(text()).toContain('No matching places among the 50 nearest')
    expect(text()).not.toContain('No places within')
  })
})

describe('lookup results that are not ready or empty', () => {
  it('claims nothing while the facility list is still loading', () => {
    mount('?lat=43.6500&lng=-79.3800', [], true)
    expect(text()).not.toContain('No places')
    expect(text()).not.toContain('No matching places')
    expect(chip('All').textContent?.trim()).toBe('All')
    expect(text()).not.toContain('0 OF 0 SHOWN')
  })

  it('shows no "0 OF" count while the nearby search is loading', () => {
    H.loading = true
    mount()
    expect(text()).not.toMatch(/0 OF \d+ SHOWN/)
  })

  it('offers no "show more" for a type with nothing nearby, and never draws the whole city for it', () => {
    H.results = FACILITIES.filter(f => f.category === 'residential').map(near)
    mount()
    click(chip('Hospital'))
    expect(text()).toContain('No hospitals within')
    expect(buttons().some(b => /^Show (more|all|50)/.test(b.textContent ?? ''))).toBe(false)
    expect(shownIds()).toEqual([])
  })

  it('keeps an empty type empty after leaving the nearest view', () => {
    H.results = FACILITIES.filter(f => f.category === 'residential').map(near)
    mount()
    showMore(); showMore(); showMore()
    click(chip('Hospital'))
    expect(shownIds()).toEqual([])
    expect(chip('Hospital').textContent?.trim()).toBe('Hospital (0)')
  })

  it('does not claim there are none when only the hours or wait filters emptied the result', () => {
    H.results = FACILITIES.slice(0, 3).map(near)
    mount('?lat=43.6500&lng=-79.3800', [place(999, 'hospital')])
    expect(text()).toContain('No matching places within')
    expect(text()).not.toContain('No places within')
  })
})

describe('visits that did not come from a lookup', () => {
  it('keeps every chip total and the distance dropdown', () => {
    mount('')
    expect(chip('All').textContent?.trim()).toBe('All (66)')
    expect(chip('Hospital').textContent?.trim()).toBe('Hospital (6)')
    expect(host.querySelector('[data-testid="proximity-toggle"]')).not.toBeNull()
    expect(text()).toContain('66 FACILITIES ACTIVE')
  })
})
