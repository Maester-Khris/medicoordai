// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { AnswerQuestion, ChatMessageResponse, Facility, Message, Session, TriageResult, TriageUIState } from '@shared/types'

const H = vi.hoisted(() => ({
  config: { demo_mode: false, starter_prompts: ['I have a fever'], downtown_fallback: { lat: 43.65, lng: -79.38 },
    modes_enabled: ['car'], lookup_enabled: false },
  coords: { lat: 43.7, lng: -79.4 },
  applyTriageResult: vi.fn(async () => {}),
  shown: null as null | { sessionId: string },
  nextActionsSession: vi.fn(),
  callTapped: vi.fn(),
  list: vi.fn(),
  nearest: null as null | ((ids: string[] | null) => void),
  showLegend: undefined as boolean | undefined,
  openTab: null as null | ((tab: string) => void),
}))
vi.mock('../../auth/useAuth', () => ({ useAuth: () => ({ user: { id: 'g1', email: undefined }, isGuest: true }) }))
vi.mock('../../hooks/useConfig', () => ({ useConfig: () => H.config }))
vi.mock('../map', () => ({ MapPanel: (props: { onNearestPlaces?: (ids: string[] | null) => void; showLegend?: boolean }) => { H.nearest = props.onNearestPlaces ?? null; H.showLegend = props.showLegend; return null } }))
vi.mock('./MobileTopBar', () => ({ MobileTopBar: () => null }))
vi.mock('./DrawerMenu', () => ({ DrawerMenu: () => null }))
vi.mock('./BottomNavBar', () => ({
  BottomNavBar: (props: { onTabChange: (tab: string) => void }) => { H.openTab = props.onTabChange; return null },
}))
vi.mock('./FacilityCardPanel', () => ({ FacilityCardPanel: () => null }))
vi.mock('./FacilityList', () => ({ FacilityList: (props: unknown) => { H.list(props); return null } }))
vi.mock('../../hooks/useGeolocation', () => ({
  useGeolocation: () => ({ coords: H.coords, requestOnce: async () => H.coords, setCoords: () => {}, permission: 'granted' }),
}))
vi.mock('../../hooks/useTriageState', () => ({
  useTriageState: () => ({
    triage: { active: false, severity: null, reasoning: null, recommendedFacility: null, nearbyFacilities: [], userCoords: null,
      routes: [], recommendedFacilityId: null, roadGeometry: null, travelMode: 'car', routeLoading: false,
      sessionId: null, ...(H.shown ? { active: true, severity: 'emergent', ...H.shown } : {}) } as TriageUIState,
    applyTriageResult: H.applyTriageResult, changeMode: async () => {}, reset: () => {},
  }),
}))
vi.mock('../../hooks/useNextActions', () => ({
  useNextActions: (sessionId: string | null) => { H.nextActionsSession(sessionId); return { getDirections: () => {} } },
}))
vi.mock('../../lib/guestEvents', () => ({ postCallEmergencyTapped: H.callTapped, postSummaryLinkTapped: vi.fn() }))
vi.mock('../../hooks/useSheetGeometry', () => ({
  useSheetGeometry: () => ({ peek: 120, half: 300, full: 600, free: 700, bottomOffset: 0, keyboardOpen: false }),
}))

import { MobileLayout } from './MobileLayout'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const COORDS = H.coords
const DURATION: AnswerQuestion = {
  slot_type: 'duration',
  options: [
    { id: 'under_hour', label: 'Under an hour', text: 'Less than an hour.' },
    { id: 'few_days', label: 'A few days', text: 'A few days.' },
  ],
}
const ONSET: AnswerQuestion = { slot_type: 'onset', options: [{ id: 'yesterday', label: 'Yesterday', text: 'Yesterday.' }] }
const SESSION = { id: 's1', user_id: 'g1', title: 't', created_at: '2026-11-24T00:00:00+00:00', updated_at: '2026-11-24T00:00:00+00:00' } as Session

function message(role: 'user' | 'assistant', content: string): Message {
  return { id: crypto.randomUUID(), session_id: 's1', user_id: 'g1', role, content, created_at: '2026-11-24T00:00:00+00:00' }
}
function reply(content: string, question: AnswerQuestion | null, triage: TriageResult | null = null): ChatMessageResponse {
  return { user_message: message('user', 'x'), assistant_message: message('assistant', content), triage, question }
}

let root: Root | null = null
let host: HTMLDivElement | null = null
const sendMessage = vi.fn()
let createSession: () => Promise<Session | null> = async () => SESSION
let shownFacilities: Facility[] = []

function draw(busyUntil: number | null): void {
  act(() => root!.render(
    <MobileLayout
      facilities={shownFacilities}
      facilitiesLoading={false}
      conversationsCache={null}
      sendMessage={sendMessage}
      createSession={createSession}
      loadOlderMessages={async () => []}
      busyUntil={busyUntil}
    />,
  ))
}
function mount(): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  draw(null)
  return host
}

const flush = () => act(async () => { await Promise.resolve() })
const group = (el: HTMLElement) => el.querySelector<HTMLElement>('[role="group"]')
const optionButtons = (el: HTMLElement) => Array.from(group(el)?.querySelectorAll<HTMLButtonElement>('button') ?? [])
const chip = (el: HTMLElement) => Array.from(el.querySelectorAll('button')).find(b => b.textContent === 'I have a fever')!

async function startWith(el: HTMLElement, first: ChatMessageResponse): Promise<void> {
  sendMessage.mockResolvedValueOnce(first)
  await act(async () => { chip(el).click() })
  await flush()
}

beforeEach(() => { Element.prototype.scrollIntoView = vi.fn(); sendMessage.mockReset(); H.applyTriageResult.mockClear(); createSession = async () => SESSION })
afterEach(() => {
  shownFacilities = []
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('MobileLayout tap answers', () => {
  it('shows the buttons under the question bubble when the response has a question', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(optionButtons(el).map(b => b.textContent)).toEqual(['Under an hour', 'A few days'])
    expect(group(el)!.getAttribute('aria-label')).toBe('How long has she had the fever?')
  })

  it('shows no buttons when the response has no question', async () => {
    const el = mount()
    await startWith(el, reply('Please call 911.', null))
    expect(group(el)).toBeNull()
  })

  it('a tap sends the canned text and the answer, once', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    sendMessage.mockResolvedValueOnce(reply('Thanks.', null))
    await act(async () => { optionButtons(el)[1].click(); optionButtons(el)[1].click() })
    await flush()
    expect(sendMessage).toHaveBeenCalledTimes(2)
    expect(sendMessage).toHaveBeenLastCalledWith('s1', 'A few days.', COORDS, { slot_type: 'duration', option_id: 'few_days' })
  })

  it('a typed or chip message carries no answer', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(sendMessage.mock.calls[0][3]).toBeUndefined()
  })

  it('the input stays enabled while buttons show', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(el.querySelector<HTMLTextAreaElement>('textarea')!.disabled).toBe(false)
    expect(el.textContent).toContain('Or type your own answer.')
  })

  it('a newer question replaces the old set', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    sendMessage.mockResolvedValueOnce(reply('When did it start?', ONSET))
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    expect(optionButtons(el).map(b => b.textContent)).toEqual(['Yesterday'])
    expect(el.querySelectorAll('[role="group"]')).toHaveLength(1)
  })

  it('the buttons go away as soon as a typed message is sent', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(group(el)).not.toBeNull()
    let finish: (r: ChatMessageResponse) => void = () => {}
    sendMessage.mockImplementationOnce(() => new Promise<ChatMessageResponse>(resolve => { finish = resolve }))
    const box = el.querySelector<HTMLTextAreaElement>('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, 'two days')
      box.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { el.querySelector<HTMLButtonElement>('button[aria-label="Send"]')!.click() })
    expect(group(el)).toBeNull()
    await act(async () => { finish(reply('Thanks.', null)) })
  })

  it('a tap does not clear a draft typed in the input', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    const box = el.querySelector<HTMLTextAreaElement>('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, 'my draft')
      box.dispatchEvent(new Event('input', { bubbles: true }))
    })
    sendMessage.mockResolvedValueOnce(reply('Thanks.', null))
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    expect(el.querySelector<HTMLTextAreaElement>('textarea')!.value).toBe('my draft')
  })

  it('a triage result clears the buttons', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(group(el)).not.toBeNull()
    const triage = { severity: 'urgent', reasoning: 'r', recommended_facility: null, nearby_facilities: [] } as TriageResult
    sendMessage.mockResolvedValueOnce(reply('Go to the clinic.', null, triage))
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    expect(group(el)).toBeNull()
    expect(H.applyTriageResult).toHaveBeenCalledTimes(1)
  })

  it('starting a new conversation clears the buttons', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(group(el)).not.toBeNull()
    const fresh = Array.from(el.querySelectorAll('button')).find(b => /new conversation/i.test(b.textContent ?? ''))!
    await act(async () => { fresh.click() })
    expect(group(el)).toBeNull()
  })

  it('the buttons are inactive while the server is busy', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    draw(Date.now() + 60_000)
    expect(optionButtons(el)).toHaveLength(2)
    expect(optionButtons(el).every(b => b.getAttribute('aria-disabled') === 'true')).toBe(true)
  })

  it('a failed tap leaves the buttons usable for another try', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    sendMessage.mockResolvedValueOnce('failed')
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    sendMessage.mockResolvedValueOnce(reply('Thanks.', null))
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    expect(sendMessage).toHaveBeenCalledTimes(3)
    expect(sendMessage).toHaveBeenLastCalledWith('s1', 'Less than an hour.', COORDS, { slot_type: 'duration', option_id: 'under_hour' })
  })
})

describe('MobileLayout taps on a result', () => {
  afterEach(() => { H.shown = null })

  // A reply can land after "New conversation": the result on screen then belongs to the old chat.
  it('credits directions and 911 to the chat of the result on screen', async () => {
    H.nextActionsSession.mockClear(); H.callTapped.mockClear()
    H.shown = { sessionId: 's-old' }
    const el = mount()
    await flush()
    expect(H.nextActionsSession).toHaveBeenLastCalledWith('s-old')
    const call = Array.from(el.querySelectorAll<HTMLElement>('a, button')).find(b => /911/.test(b.textContent ?? ''))!
    call.addEventListener('click', e => e.preventDefault())
    await act(async () => { call.click() })
    expect(H.callTapped).toHaveBeenCalledWith('s-old')
  })
})

describe('MobileLayout nearby list origin', () => {
  afterEach(() => { window.history.replaceState({}, '', '/app') })

  // the list is only drawn in the half-height sheet
  const openList = async () => {
    await act(async () => { H.openTab!('facilities') })
    await flush()
  }
  const listProps = () => H.list.mock.lastCall![0] as { origin: { lat: number; lng: number }; originIsFallback: boolean }

  it('measures from the searched address, even when GPS is available', async () => {
    window.history.replaceState({}, '', '/app?lat=43.7700&lng=-79.2500')
    H.list.mockClear()
    mount(); await openList()
    expect(listProps().origin).toEqual({ lat: 43.77, lng: -79.25 })
    expect(listProps().originIsFallback).toBe(false)
  })

  it('measures from GPS without a lookup', async () => {
    H.list.mockClear()
    mount(); await openList()
    expect(listProps().origin).toEqual(COORDS)
    expect(listProps().originIsFallback).toBe(false)
  })
})

describe('MobileLayout late replies', () => {
  const URGENT = { severity: 'urgent', reasoning: 'r', recommended_facility: null, nearby_facilities: [] } as TriageResult

  function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
    let resolve!: (value: T) => void
    const promise = new Promise<T>(done => { resolve = done })
    return { promise, resolve }
  }
  const arrive = <T,>(late: { resolve: (value: T) => void }, value: T) => act(async () => { late.resolve(value) })
  const newConversation = async (el: HTMLElement) => {
    const fresh = Array.from(el.querySelectorAll('button')).find(b => b.textContent === 'New conversation')!
    await act(async () => { fresh.click() })
  }
  /** Sends the first message of a chat and leaves its reply on the way. */
  async function sendAndWait(el: HTMLElement) {
    const late = deferred<ChatMessageResponse | 'failed'>()
    sendMessage.mockReturnValueOnce(late.promise)
    await act(async () => { chip(el).click() })
    return late
  }

  it('keeps a late reply and its result out of a new conversation', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    await newConversation(el)
    const fresh = el.textContent
    await arrive(late, reply('Go to the clinic.', null, URGENT))
    expect(el.textContent).toBe(fresh)
    expect(H.applyTriageResult).not.toHaveBeenCalled()
  })

  it('keeps a late failure and its typed text out of a new conversation', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    await newConversation(el)
    const fresh = el.textContent
    await arrive(late, 'failed' as const)
    expect(el.textContent).toBe(fresh)
    expect(el.querySelector('textarea')!.value).toBe('')
  })

  it('leaves the new conversation loading when the old reply arrives', async () => {
    const el = mount()
    const old = await sendAndWait(el)
    await newConversation(el)
    await sendAndWait(el)
    await arrive(old, reply('Old answer.', null))
    expect(el.textContent).toContain('Sending...')
    expect(el.textContent).not.toContain('Old answer.')
  })

  // The button is on screen during creation only after an earlier failure left a message there.
  it('does not pull the old chat back when a new chat is still being created', async () => {
    createSession = async () => null
    const el = mount()
    await act(async () => { chip(el).click() })
    await flush()
    const created = deferred<Session | null>()
    createSession = () => created.promise
    draw(null)
    sendMessage.mockResolvedValueOnce(reply('Go to the clinic.', null, URGENT))
    const box = el.querySelector<HTMLTextAreaElement>('textarea')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')!.set!.call(box, 'second try')
      box.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => { el.querySelector<HTMLButtonElement>('button[aria-label="Send"]')!.click() })
    await newConversation(el)
    const fresh = el.textContent
    await arrive(created, SESSION)
    await flush()
    expect(sendMessage).toHaveBeenCalledTimes(1) // the message is still sent
    expect(el.textContent).toBe(fresh)
    expect(H.applyTriageResult).not.toHaveBeenCalled()
  })
})

describe('MobileLayout Facilities list during the nearest view', () => {
  const facility = (id: string): Facility => ({
    id, name: id, category: 'hospital', source_facility_type: 'x', accepted_severity: ['urgent'],
    address: '1 Main St', lat: 43.65, lng: -79.38, wait_minutes: null,
  })
  const listed = () => (H.list.mock.lastCall![0] as { facilities: Facility[] }).facilities.map(f => f.id)

  it('lists the places the map shows, in the same order, and the full list once the view is left', () => {
    shownFacilities = ['a', 'b', 'c', 'd'].map(facility)
    mount()
    // The sheet renders the list only while the Facilities tab is open.
    act(() => H.openTab!('facilities'))
    expect(listed()).toEqual(['a', 'b', 'c', 'd'])
    act(() => H.nearest!(['c', 'a']))
    expect(listed()).toEqual(['c', 'a'])
    expect((H.list.mock.lastCall![0] as { keepOrder?: boolean }).keepOrder).toBe(true)
    act(() => H.nearest!([]))
    expect(listed()).toEqual([])
    act(() => H.nearest!(null))
    expect(listed()).toEqual(['a', 'b', 'c', 'd'])
  })
})

describe('MobileLayout legend and map bar', () => {
  it('hides_the_legend_while_the_map_bar_is_shown_and_keeps_it_otherwise', () => {
    H.config = { ...H.config, map_nav_mode: 'off' } as typeof H.config
    mount()
    expect(H.showLegend).toBe(true)
    act(() => root?.unmount()); host?.remove()
    H.config = { ...H.config, map_nav_mode: 'enforce' } as typeof H.config
    mount()
    expect(H.showLegend).toBe(false)
    H.config = { ...H.config, map_nav_mode: 'off' } as typeof H.config
  })
})
