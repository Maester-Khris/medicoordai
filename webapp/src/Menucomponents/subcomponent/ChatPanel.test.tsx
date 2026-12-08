// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { AnswerQuestion, ChatMessageResponse, ConversationsCache, Message, Session, TriageResult, TriageUIState } from '@shared/types'

const CONFIG = vi.hoisted(() => ({
  demo_mode: false,
  starter_prompts: ['I have a fever'],
  downtown_fallback: { lat: 43.65, lng: -79.38 },
  modes_enabled: ['car'],
  lookup_enabled: false,
}))
vi.mock('../../auth/useAuth', () => ({ useAuth: () => ({ isGuest: true }) }))
vi.mock('../../hooks/useConfig', () => ({ useConfig: () => CONFIG }))

import { ChatPanel } from './ChatPanel'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const COORDS = { lat: 43.7, lng: -79.4 }
const DURATION: AnswerQuestion = {
  slot_type: 'duration',
  options: [
    { id: 'under_hour', label: 'Under an hour', text: 'Less than an hour.' },
    { id: 'few_days', label: 'A few days', text: 'A few days.' },
  ],
}
const ONSET: AnswerQuestion = { slot_type: 'onset', options: [{ id: 'yesterday', label: 'Yesterday', text: 'Yesterday.' }] }
const SESSION = { id: 's1', user_id: 'g1', title: 't', created_at: '2026-11-24T00:00:00+00:00', updated_at: '2026-11-24T00:00:00+00:00' } as Session
const TRIAGE_OFF = { active: false, severity: null, reasoning: null, recommendedFacility: null, nearbyFacilities: [],
  userCoords: null, routes: [], recommendedFacilityId: null, roadGeometry: null, travelMode: 'car', routeLoading: false } as TriageUIState

function message(role: 'user' | 'assistant', content: string): Message {
  return { id: crypto.randomUUID(), session_id: 's1', user_id: 'g1', role, content, created_at: '2026-11-24T00:00:00+00:00' }
}
function reply(content: string, question: AnswerQuestion | null, triage: TriageResult | null = null): ChatMessageResponse {
  return { user_message: message('user', 'x'), assistant_message: message('assistant', content), triage, question }
}

let root: Root | null = null
let host: HTMLDivElement | null = null
const sendMessage = vi.fn()
const onTriageResult = vi.fn(async () => {})
const onNewConversation = vi.fn()
const onSwitchConversation = vi.fn()
let cache: ConversationsCache | null = null
let createSession: () => Promise<Session | null> = async () => SESSION
let prefill: { text: string; id: number } | null = null

function draw(busyUntil: number | null, geo: { coords: { lat: number; lng: number } | null; permission: PermissionState } = { coords: COORDS, permission: 'granted' }): void {
  act(() => root!.render(
    <ChatPanel
      user={{ id: 'g1', email: undefined }}
      cache={cache}
      sendMessage={sendMessage}
      createSession={createSession}
      loadOlderMessages={async () => []}
      geo={{ coords: geo.coords, requestOnce: async () => geo.coords, permission: geo.permission }}
      profile={null}
      triage={TRIAGE_OFF}
      onTriageResult={onTriageResult}
      onModeChange={() => {}}
      onSelectFacility={() => {}}
      onNewConversation={onNewConversation}
      onSwitchConversation={onSwitchConversation}
      busyUntil={busyUntil}
      prefill={prefill}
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

async function startWith(el: HTMLElement, first: ChatMessageResponse): Promise<void> {
  sendMessage.mockResolvedValueOnce(first)
  await act(async () => { el.querySelector<HTMLButtonElement>('[data-testid="starter-prompt"]')!.click() })
  await flush()
}

beforeEach(() => { Element.prototype.scrollIntoView = vi.fn(); sendMessage.mockReset(); onTriageResult.mockClear(); onNewConversation.mockClear(); onSwitchConversation.mockClear(); cache = null; createSession = async () => SESSION; prefill = null })
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('ChatPanel tap answers', () => {
  it('shows the buttons under the last assistant message when the response has a question', async () => {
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
    expect(el.textContent).toContain('A few days.')
  })

  it('a typed message carries no answer', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(sendMessage.mock.calls[0][3]).toBeUndefined()
  })

  it('the text box stays enabled while buttons show', async () => {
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
    await act(async () => { box.parentElement!.querySelector<HTMLButtonElement>('button')!.click() })
    expect(group(el)).toBeNull()
    await act(async () => { finish(reply('Thanks.', null)) })
  })

  it('a triage result clears the buttons', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    const triage = { severity: 'urgent', reasoning: 'r', recommended_facility: null, nearby_facilities: [] } as TriageResult
    expect(group(el)).not.toBeNull()
    sendMessage.mockResolvedValueOnce(reply('Go to the clinic.', null, triage))
    await act(async () => { optionButtons(el)[0].click() })
    await flush()
    expect(group(el)).toBeNull()
    expect(onTriageResult).toHaveBeenCalledTimes(1)
  })

  it('starting a new conversation clears the buttons', async () => {
    const el = mount()
    await startWith(el, reply('How long has she had the fever?', DURATION))
    expect(group(el)).not.toBeNull()
    const fresh = Array.from(el.querySelectorAll('button')).find(b => /new/i.test(b.textContent ?? ''))!
    await act(async () => { fresh.click() })
    expect(group(el)).toBeNull()
    expect(onNewConversation).toHaveBeenCalledTimes(1)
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

describe('ChatPanel past conversations', () => {
  // s1 is the chat that gets opened by the first message; s2 is an older one.
  const OLDER = { ...SESSION, id: 's2', title: 'older chat' } as Session

  async function pick(el: HTMLElement, title: string): Promise<void> {
    const byText = (text: string) =>
      Array.from(el.querySelectorAll('button')).find(b => b.textContent?.includes(text))!
    await act(async () => { byText('Past conversations').click() })
    await act(async () => { byText(title).click() })
  }

  it('drops the shown result when another chat is chosen', async () => {
    cache = { sessions: [{ ...SESSION, title: 'current chat' }, OLDER], messages: { s1: [], s2: [] } }
    const el = mount()
    await startWith(el, reply('Please call 911.', null))
    await pick(el, 'older chat')
    expect(onSwitchConversation).toHaveBeenCalledTimes(1)
    expect(onNewConversation).not.toHaveBeenCalled()
  })

  it('keeps the result when the open chat is chosen again', async () => {
    cache = { sessions: [{ ...SESSION, title: 'current chat' }, OLDER], messages: { s1: [], s2: [] } }
    const el = mount()
    await startWith(el, reply('Please call 911.', null))
    await pick(el, 'current chat')
    expect(onSwitchConversation).not.toHaveBeenCalled()
  })

  const URGENT = { severity: 'urgent', reasoning: 'r', recommended_facility: null, nearby_facilities: [] } as TriageResult

  function deferred<T>(): { promise: Promise<T>; resolve: (value: T) => void } {
    let resolve!: (value: T) => void
    const promise = new Promise<T>(done => { resolve = done })
    return { promise, resolve }
  }

  /** Opens chat s1, then sends a second message whose reply is still on its way. */
  async function sendAndWait(el: HTMLElement) {
    cache = {
      sessions: [{ ...SESSION, title: 'current chat' }, OLDER],
      messages: { s1: [], s2: [message('assistant', 'older question')] },
    }
    draw(null)
    await startWith(el, reply('How long has she had the fever?', DURATION))
    const late = deferred<ChatMessageResponse | 'failed'>()
    sendMessage.mockReturnValueOnce(late.promise)
    await act(async () => { optionButtons(el)[0].click() })
    return late
  }

  const arrive = <T,>(late: { resolve: (value: T) => void }, value: T) => act(async () => { late.resolve(value) })

  it('keeps a late reply and its result out of another chat', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    await pick(el, 'older chat')
    await arrive(late, reply('Go to the clinic.', null, URGENT))
    expect(el.textContent).toContain('older question')
    expect(el.textContent).not.toContain('Go to the clinic.')
    expect(onTriageResult).not.toHaveBeenCalled()
  })

  it('keeps a late failure and its typed text out of another chat', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    await pick(el, 'older chat')
    const before = el.textContent
    await arrive(late, 'failed' as const)
    expect(el.textContent).toBe(before)
    expect(el.querySelector('textarea')!.value).toBe('')
  })

  it('stops showing the loading state of the chat that was left', async () => {
    const el = mount()
    await sendAndWait(el)
    const loading = el.innerHTML
    await pick(el, 'older chat')
    await pick(el, 'older chat')
    expect(loading).toContain('animate-bounce')
    expect(el.innerHTML).not.toContain('animate-bounce')
  })

  it('shows the reply when the visitor switched away and back before it arrived', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    await pick(el, 'older chat')
    await pick(el, 'current chat')
    await arrive(late, reply('Go to the clinic.', null, URGENT))
    expect(el.textContent).toContain('Go to the clinic.')
    expect(onTriageResult).toHaveBeenCalledTimes(1)
  })

  it('applies no result after the panel is replaced by a new conversation', async () => {
    const el = mount()
    const late = await sendAndWait(el)
    act(() => root!.unmount())
    root = null
    await arrive(late, reply('Go to the clinic.', null, URGENT))
    expect(onTriageResult).not.toHaveBeenCalled()
  })

  it('does not pull the visitor back when a new chat is still being created', async () => {
    cache = { sessions: [OLDER], messages: { s2: [message('assistant', 'older question')] } }
    const created = deferred<Session | null>()
    createSession = () => created.promise
    const el = mount()
    sendMessage.mockResolvedValueOnce(reply('Go to the clinic.', null, URGENT))
    await act(async () => { el.querySelector<HTMLButtonElement>('[data-testid="starter-prompt"]')!.click() })
    await pick(el, 'older chat')
    await arrive(created, SESSION)
    await flush()
    expect(sendMessage).toHaveBeenCalledTimes(1) // the message is still sent
    expect(el.textContent).toContain('older question')
    expect(el.textContent).not.toContain('Go to the clinic.')
    expect(onTriageResult).not.toHaveBeenCalled()
  })
})

describe('ChatPanel prefill', () => {
  it('puts the text from the map bar in the box without sending it', () => {
    const el = mount()
    prefill = { text: 'crushing chest pain', id: 1 }
    draw(null)
    expect(el.querySelector<HTMLTextAreaElement>('textarea')!.value).toBe('crushing chest pain')
    expect(sendMessage).not.toHaveBeenCalled()
  })

  it('a second prefill replaces the first', () => {
    const el = mount()
    prefill = { text: 'first', id: 1 }
    draw(null)
    prefill = { text: 'second', id: 2 }
    draw(null)
    expect(el.querySelector<HTMLTextAreaElement>('textarea')!.value).toBe('second')
  })

  it('says_location_synced_only_when_there_are_coordinates', () => {
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
    draw(null, { coords: null, permission: 'prompt' })
    expect(host.textContent).not.toContain('Location synced')
    expect(host.textContent).toContain('Secure')
    act(() => root!.unmount())
    root = createRoot(host)
    draw(null)
    expect(host.textContent).toContain('Location synced')
  })
})
