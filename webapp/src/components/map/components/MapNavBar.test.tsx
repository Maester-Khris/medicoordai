// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { Facility, FacilityCandidate, MapAlternative, MapNavMode } from '../../../../../shared/types'
import type { UseMapNavResult } from '../../../hooks/useMapNav'

const postGeocodeMock = vi.fn()
vi.mock('../../../lib/geocode', () => ({
  postGeocode: (...args: unknown[]) => postGeocodeMock(...args),
}))

import { MapNavBar } from './MapNavBar'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FACILITIES: Facility[] = [
  { id: 'f1', name: 'Toronto General Hospital', category: 'hospital', source_facility_type: 'x', accepted_severity: ['urgent'], address: '200 Elizabeth St', lat: 43.659, lng: -79.388 },
  { id: 'f2', name: 'Riverdale Walk-in Clinic', category: 'ambulatory', source_facility_type: 'x', accepted_severity: ['routine'], address: '1 Gerrard St E', lat: 43.66, lng: -79.35 },
]

function fakeNav(over: Partial<UseMapNavResult> = {}): UseMapNavResult {
  return {
    submit: vi.fn(), status: 'idle', answer: null, alternatives: [], hospitals: [], undo: vi.fn(),
    canUndo: false, appliedChips: [], removeChip: vi.fn(), runAlternative: vi.fn(), ...over,
  }
}

let root: Root | null = null
let host: HTMLDivElement
const onOpenChat = vi.fn()

function render(nav: UseMapNavResult, mode: MapNavMode = 'enforce', draftResetKey = 0): void {
  act(() => root!.render(<MapNavBar mode={mode} nav={nav} facilities={FACILITIES} onOpenChat={onOpenChat} draftResetKey={draftResetKey} />))
}
function setValue(el: HTMLInputElement, value: string): void {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  act(() => { setter.call(el, value); el.dispatchEvent(new Event('input', { bubbles: true })) })
}
const askInput = () => host.querySelector<HTMLInputElement>('input[aria-label="Ask the map"]')!
const button = (text: string) =>
  Array.from(host.querySelectorAll('button')).find(b => (b.textContent ?? '').trim() === text) as HTMLButtonElement | undefined
const byLabel = (label: string) => host.querySelector<HTMLElement>(`[aria-label="${label}"]`)
const click = (el: HTMLElement | null | undefined) => act(() => { el!.click() })
function ask(text: string): void {
  setValue(askInput(), text)
  click(button('Go'))
}

beforeEach(() => {
  postGeocodeMock.mockReset()
  onOpenChat.mockReset()
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
})
afterEach(() => {
  act(() => root?.unmount())
  root = null
  host.remove()
})

describe('MapNavBar', () => {
  it('bar_renders_nothing_when_mode_off', () => {
    render(fakeNav(), 'off')
    expect(host.innerHTML).toBe('')
    render(fakeNav(), 'enforce')
    expect(askInput()).not.toBeNull()
  })

  it('sends the trimmed query with no anchor and clears the box', () => {
    const nav = fakeNav()
    render(nav)
    ask('  show hospitals open now  ')
    expect(nav.submit).toHaveBeenCalledWith('show hospitals open now', null)
    expect(askInput().value).toBe('')
  })

  it('does not send an empty query', () => {
    const nav = fakeNav()
    render(nav)
    ask('   ')
    expect(nav.submit).not.toHaveBeenCalled()
  })

  it('@ suggests facility names from the page data and inserts the picked name', () => {
    render(fakeNav())
    setValue(askInput(), 'compare @gen')
    const options = Array.from(host.querySelectorAll('[role="option"]'))
    expect(options.map(o => o.textContent)).toContain('Toronto General Hospital')
    expect(options.map(o => o.textContent)).not.toContain('Riverdale Walk-in Clinic')
    click(options.find(o => o.textContent === 'Toronto General Hospital') as HTMLElement)
    expect(askInput().value).toBe('compare Toronto General Hospital ')
  })

  it('@facilities is offered and inserts the word facilities', () => {
    render(fakeNav())
    setValue(askInput(), 'show @fac')
    const option = Array.from(host.querySelectorAll('[role="option"]')).find(o => o.textContent === '@facilities')
    expect(option).toBeDefined()
    click(option as HTMLElement)
    expect(askInput().value).toBe('show facilities ')
  })

  it('location_chip_sends_anchor_in_body_never_in_url', async () => {
    postGeocodeMock.mockResolvedValue({ lat: 43.65, lng: -79.38, label: '100 Queen St W, Toronto' })
    const nav = fakeNav()
    const hrefBefore = window.location.href
    render(nav)
    click(button('@location'))
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="Place or address"]')!, '100 Queen St W')
    await act(async () => { button('Find place')!.click() })
    expect(postGeocodeMock).toHaveBeenCalledTimes(1)
    expect(postGeocodeMock).toHaveBeenCalledWith('100 Queen St W') // the text only; the model never sees coordinates
    expect(host.textContent).toContain('100 Queen St W, Toronto')
    ask('hospitals near there')
    expect(nav.submit).toHaveBeenCalledWith('hospitals near there', { lat: 43.65, lng: -79.38 })
    expect(window.location.href).toBe(hrefBefore)
    expect(window.location.href).not.toContain('43.65')
  })

  it('a place that cannot be found shows a notice and sends no anchor', async () => {
    postGeocodeMock.mockRejectedValue(new Error('not_found'))
    const nav = fakeNav()
    render(nav)
    click(button('@location'))
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="Place or address"]')!, 'nowhere at all')
    await act(async () => { button('Find place')!.click() })
    expect(host.textContent).toContain("Couldn't find that place")
    ask('hospitals near there')
    expect(nav.submit).toHaveBeenCalledWith('hospitals near there', null)
  })

  it('removing the place chip drops the anchor', async () => {
    postGeocodeMock.mockResolvedValue({ lat: 43.65, lng: -79.38, label: 'Union Station' })
    const nav = fakeNav()
    render(nav)
    click(button('@location'))
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="Place or address"]')!, 'Union Station')
    await act(async () => { button('Find place')!.click() })
    click(byLabel('Remove place'))
    ask('hospitals')
    expect(nav.submit).toHaveBeenCalledWith('hospitals', null)
  })

  it('shows that it is working while a request is pending', () => {
    render(fakeNav({ status: 'pending' }))
    expect(host.textContent).toContain('Working')
  })

  it('undo_button_and_chips_render_after_apply', () => {
    const nav = fakeNav({ status: 'applied', answer: 'Found 2 facilities.', appliedChips: ['Hospitals', 'Open now'], canUndo: true })
    render(nav)
    expect(host.querySelector('[data-testid="map-nav-answer"]')?.textContent).toBe('Found 2 facilities.')
    expect(host.textContent).toContain('Hospitals')
    click(byLabel('Remove Open now'))
    expect(nav.removeChip).toHaveBeenCalledWith(1)
    click(button('Undo'))
    expect(nav.undo).toHaveBeenCalledTimes(1)
  })

  it('shows no Undo when there is nothing to undo', () => {
    render(fakeNav({ status: 'idle', canUndo: false }))
    expect(button('Undo')).toBeUndefined()
  })

  it('alternatives_chips_run_on_tap', () => {
    const alternative: MapAlternative = {
      label: 'Widen to 10 km',
      plan: { steps: [{ action: 'search_facilities', category: 'hospital', open_now: false, origin: 'user', radius_km: 10, sort: 'distance', limit: 3 }] },
    }
    const nav = fakeNav({ status: 'no_match', answer: 'No matching facilities were found.', alternatives: [alternative] })
    render(nav)
    click(button('Widen to 10 km'))
    expect(nav.runAlternative).toHaveBeenCalledWith(alternative)
  })

  it('red_flag_strip_shows_911_and_prefilled_chat_button', () => {
    const hospital: FacilityCandidate = { id: 'f1', name: 'Toronto General Hospital', category: 'hospital', address: '200 Elizabeth St', lat: 43.659, lng: -79.388, distanceKm: 1.2 }
    const nav = fakeNav()
    render(nav)
    ask('crushing chest pain')
    render(fakeNav({ status: 'red_flag', hospitals: [hospital] }))
    const strip = host.querySelector('[data-testid="map-nav-redflag"]')
    expect(strip).not.toBeNull()
    expect(strip!.textContent).toContain('Call 911 now')
    expect(strip!.textContent).toContain('Toronto General Hospital')
    click(button('Open symptom chat'))
    expect(onOpenChat).toHaveBeenCalledWith('crushing chest pain') // prefilled, never sent by the bar
  })

  it.each(['unavailable', 'empty', 'rejected'] as const)('%s keeps the notice and offers the symptom chat with the typed text', status => {
    const nav = fakeNav()
    render(nav)
    ask('my head hurts')
    render(fakeNav({ status, answer: "Couldn't update the map from that." }))
    expect(host.querySelector('[data-testid="map-nav-answer"]')?.textContent).toBe("Couldn't update the map from that.")
    click(button('Ask in symptom chat'))
    expect(onOpenChat).toHaveBeenCalledWith('my head hurts')
  })

  describe('layout', () => {
    it('go_and_at_location_sit_in_the_same_row_as_the_input_without_wrapping', () => {
      render(fakeNav())
      const row = askInput().parentElement!
      expect(row.contains(button('Go')!)).toBe(true)
      expect(row.contains(button('@location')!)).toBe(true)
      expect(row.style.flexWrap).not.toBe('wrap')
      expect(askInput().style.minWidth).toBe('0px')
    })

    it('the_bar_scrolls_inside_a_capped_card_instead_of_clipping_its_chips_and_undo', () => {
      render(fakeNav({ canUndo: true, appliedChips: ['Hospitals', 'Within 3 km'] }))
      const bar = askInput().closest('form')!.parentElement as HTMLElement
      expect(bar.style.overflowY).toBe('auto')
      expect(bar.style.maxHeight).toBe('100%')
      expect(button('Undo')).toBeDefined()
    })
  })

  it('placeholder_is_short_enough_for_a_phone_input', () => {
    render(fakeNav())
    expect(askInput().placeholder.length).toBeLessThanOrEqual(20)
  })
})

describe('MapNavBar unsent draft', () => {
  it('is discarded when the draft reset key changes (New conversation), kept otherwise', () => {
    const nav = fakeNav()
    render(nav, 'enforce', 0)
    setValue(askInput(), 'hospitals within 5 km')
    render(nav, 'enforce', 0)
    expect(askInput().value).toBe('hospitals within 5 km')
    render(nav, 'enforce', 1)
    expect(askInput().value).toBe('')
    expect(nav.submit).not.toHaveBeenCalled()
  })
})
