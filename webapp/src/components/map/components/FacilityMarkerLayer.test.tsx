// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createRef, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { Facility } from '../../../../../shared/types'

const H = vi.hoisted(() => ({ isMobile: false, popups: [] as Record<string, unknown>[], icons: [] as string[], zOffsets: [] as number[], names: [] as Array<{ title?: string; alt?: string }>, triageActive: false }))
vi.mock('react-leaflet', () => ({
  Marker: ({ children, icon, zIndexOffset, title, alt }: { children: ReactNode; icon: { options: { html: string } }; zIndexOffset?: number; title?: string; alt?: string }) => {
    H.icons.push(icon.options.html)
    H.names.push({ title, alt })
    H.zOffsets.push(zIndexOffset ?? 0)
    return <div data-testid="marker">{children}</div>
  },
  Popup: ({ children, ...props }: { children: ReactNode }) => { H.popups.push(props); return <div data-testid="popup">{children}</div> },
  useMap: () => ({ on: () => {}, off: () => {} }),
}))
vi.mock('../context/MapContext', () => ({
  useMapContext: () => ({ activeTriage: { active: H.triageActive, sessionId: null }, recommendedId: null, isMobile: H.isMobile }),
}))
vi.mock('../../../lib/guestEvents', () => ({ postDirectionsTapped: vi.fn() }))

import { FacilityMarkerLayer } from './FacilityMarkerLayer'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const facility = (id: string, category: 'hospital' | 'ambulatory' | 'residential', lat = 43.65): Facility => ({
  id, name: `Place ${id}`, category, source_facility_type: 'x', accepted_severity: ['urgent'],
  address: '1 Main St', lat, lng: -79.38, wait_minutes: null,
})
let root: Root
let host: HTMLDivElement
const mount = (facilities: Facility[], openIds = new Set(['a'])) => act(() => root.render(
  <FacilityMarkerLayer displayedFacilities={facilities} triageCandidates={[]}
    pinnedIdRef={createRef<string | null>() as never} openIds={openIds}
    popupPadding={{ top: 180, bottom: 200 }} />))
const markers = () => host.querySelectorAll('[data-testid=marker]')

beforeEach(() => { H.popups = []; H.icons = []; H.zOffsets = []; H.names = []; H.triageActive = false; host = document.createElement('div'); root = createRoot(host) })
afterEach(() => act(() => root.unmount()))

describe('popups', () => {
  it.each([false, true])('one at a time: the popup opened on arrival closes like any other (small screen: %s)', isMobile => {
    H.isMobile = isMobile
    mount([facility('a', 'hospital')])
    const props = H.popups.at(-1)!
    expect(props.autoClose).not.toBe(false)
    expect(props.closeOnClick).not.toBe(false)
  })

  it('pans the map so a popup clears the controls and the bottom of the map', () => {
    mount([facility('a', 'hospital')])
    expect(H.popups.at(-1)).toMatchObject({ autoPan: true, autoPanPaddingTopLeft: [10, 180], autoPanPaddingBottomRight: [10, 200] })
  })
})

describe('places that share a location', () => {
  it('draws one marker with their number and lists every one in its popup', () => {
    mount([facility('a', 'ambulatory'), facility('b', 'ambulatory'), facility('c', 'ambulatory'), facility('d', 'hospital', 43.7)])
    expect(markers()).toHaveLength(2)
    expect(H.icons[0]).toContain('>3<')
    const first = markers()[0].textContent ?? ''
    expect(first).toContain('3 places at this location')
    for (const id of ['a', 'b', 'c']) expect(first).toContain(`Place ${id}`)
    expect(first.match(/Directions/g)).toHaveLength(3)
    expect(H.icons[1]).not.toContain('>1<')
  })

  it('uses a neutral marker when the types differ', () => {
    mount([facility('a', 'ambulatory'), facility('b', 'residential')])
    expect(H.icons[0]).toContain('#94A3B8')
  })
})

describe('highlight from a map plan', () => {
  const mountRing = (facilities: Facility[], highlightedIds?: ReadonlySet<string>, focusedId?: string | null) => act(() => root.render(
    <FacilityMarkerLayer displayedFacilities={facilities} triageCandidates={[]}
      pinnedIdRef={createRef<string | null>() as never} highlightedIds={highlightedIds} focusedId={focusedId} />))

  it('highlighted_ids_get_ring_and_focused_popup_is_bold', () => {
    mountRing(
      [facility('a', 'hospital'), facility('b', 'hospital', 43.7), facility('c', 'ambulatory', 43.8)],
      new Set(['a', 'b']),
      'b',
    )
    expect(H.icons[0]).toContain('data-highlight="true"')
    expect(H.icons[1]).toContain('data-highlight="true"')
    expect(H.icons[2]).not.toContain('data-highlight')
    expect(H.icons[1]).toContain('data-focused="true"')
    expect(H.icons[0]).not.toContain('data-focused')
    expect(H.zOffsets[1]).toBeGreaterThan(H.zOffsets[0]) // the focused place is drawn on top
    expect(H.zOffsets[1]).toBeGreaterThan(H.zOffsets[2])
    const bold = markers()[1].querySelector('[data-focused="true"]')
    expect(bold?.textContent).toContain('Place b')
    expect(markers()[0].querySelector('[data-focused="true"]')).toBeNull()
  })

  it('draws no ring and no bold popup when nothing is highlighted or focused', () => {
    mountRing([facility('a', 'hospital'), facility('b', 'ambulatory', 43.7)])
    for (const html of H.icons) expect(html).not.toMatch(/data-highlight|data-focused/)
    expect(host.querySelector('[data-focused="true"]')).toBeNull()
    expect(H.zOffsets.every(z => z === 0)).toBe(true)
  })
})

describe('marker names for assistive technology (M-015)', () => {
  it('markers_have_accessible_names', () => {
    mount([facility('a', 'hospital'), facility('b', 'ambulatory', 43.7)])
    expect(H.names).toEqual([{ title: 'Place a', alt: 'Place a' }, { title: 'Place b', alt: 'Place b' }])
    expect(H.icons[0]).toContain('aria-label="Place a"')
    expect(H.icons[1]).toContain('aria-label="Place b"')
  })

  it('a grouped marker says how many places are at that location', () => {
    mount([facility('a', 'ambulatory'), facility('b', 'ambulatory'), facility('c', 'ambulatory')])
    expect(H.names).toEqual([{ title: '3 places at this location', alt: '3 places at this location' }])
    expect(H.icons[0]).toContain('aria-label="3 places at this location"')
  })

  it('a name with quotes or markup cannot break out of the label', () => {
    mount([{ ...facility('a', 'hospital'), name: 'Dr. "Smith" & <b>Sons</b>' }])
    expect(H.icons[0]).toContain('aria-label="Dr. &quot;Smith&quot; &amp; &lt;b&gt;Sons&lt;/b&gt;"')
    expect(H.icons[0]).not.toContain('<b>Sons')
  })

  it('markers of a triage result are named too', () => {
    H.triageActive = true
    act(() => root.render(
      <FacilityMarkerLayer displayedFacilities={[]} pinnedIdRef={createRef<string | null>() as never}
        triageCandidates={[{ id: 't1', name: 'Triage Hospital', category: 'hospital', address: '1 Main St', lat: 43.65, lng: -79.38, distanceKm: 1 }]} />))
    expect(H.names).toEqual([{ title: 'Triage Hospital', alt: 'Triage Hospital' }])
    expect(H.icons[0]).toContain('aria-label="Triage Hospital"')
  })
})
