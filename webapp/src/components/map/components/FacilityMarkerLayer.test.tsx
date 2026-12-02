// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, createRef, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { Facility } from '../../../../../shared/types'

const H = vi.hoisted(() => ({ isMobile: false, popups: [] as Record<string, unknown>[], icons: [] as string[] }))
vi.mock('react-leaflet', () => ({
  Marker: ({ children, icon }: { children: ReactNode; icon: { options: { html: string } } }) => {
    H.icons.push(icon.options.html)
    return <div data-testid="marker">{children}</div>
  },
  Popup: ({ children, ...props }: { children: ReactNode }) => { H.popups.push(props); return <div data-testid="popup">{children}</div> },
  useMap: () => ({ on: () => {}, off: () => {} }),
}))
vi.mock('../context/MapContext', () => ({
  useMapContext: () => ({ activeTriage: { active: false, sessionId: null }, recommendedId: null, isMobile: H.isMobile }),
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

beforeEach(() => { H.popups = []; H.icons = []; host = document.createElement('div'); root = createRoot(host) })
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
