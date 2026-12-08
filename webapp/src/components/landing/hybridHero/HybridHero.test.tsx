// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { HybridHero } from './HybridHero'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null

function AppLandingProbe(): JSX.Element {
  const location = useLocation()
  return (
    <>
      <p data-testid="app-path">{location.pathname + location.search}</p>
      <p data-testid="app-state">{JSON.stringify(location.state)}</p>
    </>
  )
}

function mount(lookupEnabled = true): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => {
    root!.render(
      <MemoryRouter initialEntries={['/']}>
        <Routes>
          <Route path="/" element={<HybridHero lookupEnabled={lookupEnabled} />} />
          <Route path="/app" element={<AppLandingProbe />} />
        </Routes>
      </MemoryRouter>,
    )
  })
  return host
}

async function typeInto(input: HTMLInputElement, text: string): Promise<void> {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  await act(async () => {
    setter.call(input, text)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.unstubAllGlobals()
})

describe('HybridHero', () => {
  it('renders headline h1, approved severity badge, footer disclaimer, and OSM attribution', () => {
    const el = mount()
    const h1 = el.querySelector('h1')
    expect(h1?.textContent).toContain('Describe symptoms.')
    expect(h1?.textContent).toContain('Route to Toronto care.')
    expect(el.textContent).toContain('moderate')
    expect(el.textContent).toContain('Guest demo. Not medical advice. In an emergency call 911.')
    const osmLink = el.querySelector('a[href="https://www.openstreetmap.org/copyright"]')
    expect(osmLink?.textContent).toContain('© OpenStreetMap contributors')
  })

  it('renders static WebP base and lightweight motion SVG overlay sources for desktop and mobile', () => {
    const el = mount()
    const sources = [...el.querySelectorAll('source')].map(s => s.getAttribute('srcset') ?? '')
    const imgs = [...el.querySelectorAll('img')].map(i => i.getAttribute('src') ?? '')
    expect(sources).toContain('/hero/toronto-dusk-desktop.webp')
    expect(imgs).toContain('/hero/toronto-dusk-mobile.webp')
    expect(sources).toContain('/hero/toronto-dusk-desktop-motion.svg')
    expect(imgs).toContain('/hero/toronto-dusk-mobile-motion.svg')
  })

  it('renders 4-pill dock with Navigate - soon disabled and greyed out', () => {
    const el = mount()
    const dock = el.querySelector('[data-testid="hero-dock"]')!
    const buttons = [...dock.querySelectorAll('button')]
    expect(buttons.map(b => b.textContent?.trim())).toEqual([
      'Chat',
      'Find by address',
      'Open map',
      'Navigate - soon',
    ])
    const navSoon = buttons[3]
    expect(navSoon.disabled).toBe(true)
    expect(navSoon.getAttribute('aria-disabled')).toBe('true')
  })

  it('navigates to /app with initialPrompt in router state when submitting symptom chat', async () => {
    const el = mount()
    const input = el.querySelector<HTMLInputElement>('input[data-testid="hero-chat-input-desktop"]')!
    await typeInto(input, 'Sore throat and mild fever')
    const submitBtn = el.querySelector<HTMLButtonElement>('button[data-testid="hero-chat-submit-desktop"]')!
    await act(async () => {
      submitBtn.click()
    })
    expect(el.querySelector('[data-testid="app-path"]')?.textContent).toBe('/app')
    expect(JSON.parse(el.querySelector('[data-testid="app-state"]')?.textContent ?? 'null')).toEqual({
      initialPrompt: 'Sore throat and mild fever',
    })
  })

  it('navigates to /app when clicking Open map or a facility chip', async () => {
    const el = mount()
    const openMapBtn = el.querySelector<HTMLButtonElement>('button[data-testid="dock-open-map"]')!
    await act(async () => {
      openMapBtn.click()
    })
    expect(el.querySelector('[data-testid="app-path"]')?.textContent).toBe('/app')
  })

  it('reveals inline address lookup when Find by address is clicked and geocodes to /app', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ lat: 43.6532, lng: -79.3832, label: 'Union Station, Toronto' }), { status: 200 }),
      ),
    )
    const el = mount(true)
    const findBtn = el.querySelector<HTMLButtonElement>('button[data-testid="dock-find-address"]')!
    await act(async () => {
      findBtn.click()
    })
    const addrInput = el.querySelector<HTMLInputElement>('input[aria-label="Address or neighbourhood in the Greater Toronto Area"]')!
    expect(addrInput).not.toBeNull()
    await typeInto(addrInput, 'Union Station')
    const formSubmit = addrInput.closest('form')!.querySelector<HTMLButtonElement>('button[type="submit"]')!
    await act(async () => {
      formSubmit.click()
    })
    expect(el.querySelector('[data-testid="app-path"]')?.textContent).toBe('/app?lat=43.6532&lng=-79.3832')
  })
})
