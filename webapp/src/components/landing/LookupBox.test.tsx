// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { LookupBox } from './LookupBox'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const TYPED = 'My Secret Street 5'
let root: Root | null = null
let host: HTMLDivElement | null = null

function Landed(): JSX.Element {
  const location = useLocation()
  return (
    <>
      <p data-testid="landed">{location.pathname + location.search}</p>
      <p data-testid="state">{JSON.stringify(location.state)}</p>
    </>
  )
}

function mount(): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(
    <MemoryRouter initialEntries={['/']}>
      <Routes>
        <Route path="/" element={<LookupBox />} />
        <Route path="/app" element={<Landed />} />
      </Routes>
    </MemoryRouter>,
  ))
  return host
}

async function type(el: HTMLElement, text: string): Promise<void> {
  const input = el.querySelector('input')!
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(input, text)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function submit(el: HTMLElement): Promise<void> {
  await act(async () => { el.querySelector('button')!.click() })
}

function reply(status: number, body: unknown): void {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status })))
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.unstubAllGlobals()
})

describe('LookupBox', () => {
  it('shows an input, a Find button, the 911 note and both attribution links when idle', () => {
    const el = mount()
    expect(el.querySelector('input')).not.toBeNull()
    expect(el.querySelector('button')!.textContent).toBe('Find')
    expect(el.textContent).toContain('911')
    const hrefs = [...el.querySelectorAll('a')].map(a => a.getAttribute('href') ?? '')
    expect(hrefs.some(h => h.includes('geoapify.com'))).toBe(true)
    expect(hrefs.some(h => h.includes('openstreetmap.org'))).toBe(true)
    expect(el.querySelector('[role=alert]')).toBeNull()
  })

  it.each([
    [404, { code: 'not_found' }, 'We could not find that in the Greater Toronto Area. Try a street address or a neighbourhood.'],
    [429, { code: 'busy', retry_after: 37 }, 'Too many lookups. Try again in 37 seconds.'],
    [429, { code: 'daily_cap' }, 'Lookup is busy today. Try again tomorrow, or use the chat.'],
    [503, { code: 'unavailable' }, 'Lookup is unavailable right now.'],
  ])('shows the exact copy for %i %j', async (status, body, copy) => {
    reply(status, body)
    const el = mount()
    await type(el, TYPED)
    await submit(el)
    expect(el.querySelector('[role=alert]')!.textContent).toBe(copy)
  })

  it('navigates to the map with rounded coordinates and never puts the typed text in the URL', async () => {
    reply(200, { lat: 43.653212, lng: -79.38321, label: 'x' })
    const el = mount()
    await type(el, TYPED)
    await submit(el)
    const landed = el.querySelector('[data-testid=landed]')!.textContent!
    expect(landed).toBe('/app?lat=43.6532&lng=-79.3832')
    expect(decodeURIComponent(landed)).not.toContain('Secret')
  })

  it('carries the geocoder label in navigation state, not in the URL', async () => {
    reply(200, { lat: 43.653212, lng: -79.38321, label: 'Danforth Ave, Toronto' })
    const el = mount()
    await type(el, TYPED)
    await submit(el)
    expect(JSON.parse(el.querySelector('[data-testid=state]')!.textContent!)).toEqual({ label: 'Danforth Ave, Toronto' })
    const landed = decodeURIComponent(el.querySelector('[data-testid=landed]')!.textContent!)
    expect(landed).not.toContain('Danforth')
    expect(landed).not.toContain('Secret')
  })

  it('disables the button while a lookup is in flight', async () => {
    vi.stubGlobal('fetch', vi.fn().mockReturnValue(new Promise(() => {})))
    const el = mount()
    await type(el, TYPED)
    await submit(el)
    expect(el.querySelector('button')!.disabled).toBe(true)
  })
})
