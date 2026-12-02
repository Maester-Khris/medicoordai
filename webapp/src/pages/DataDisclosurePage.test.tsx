// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import type { ReactNode } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router-dom'
import DataDisclosurePage from './DataDisclosurePage'

// The real layout pulls in sign-in, which needs settings the tests do not have.
vi.mock('../components/legal/LegalPageLayout', () => ({
  LegalPageLayout: ({ children, lastUpdated }: { children: ReactNode; lastUpdated: string }) => (
    <div><p>{lastUpdated}</p>{children}</div>
  ),
}))

const text = (): string => {
  const host = document.createElement('div')
  host.innerHTML = renderToStaticMarkup(<MemoryRouter><DataDisclosurePage /></MemoryRouter>)
  host.querySelectorAll('script').forEach(s => s.remove())
  return (host.textContent ?? '').toLowerCase()
}

describe('DataDisclosurePage', () => {
  it.each([
    'conversation started',
    'recommendation shown',
    'route drawn',
    'travel mode changed',
    'follow-up question asked',
    'answer tapped',
    'summary shown',
    'summary link tapped',
    'address lookup shown',
    'directions tap',
    '911 button tap',
  ])('lists the usage record: %s', record => {
    expect(text()).toContain(record)
  })

  it('says which lookup records share the random browser ID with chat', () => {
    expect(text()).toContain('records of a shown address lookup and of taps after it use the same random browser id as chat')
  })

  it('limits the no-text promise to usage records, since comments are free text', () => {
    expect(text()).toContain('usage records hold no address, location or message text')
    expect(text()).not.toContain('these records hold no')
  })

  it('gives the one-minute IP window for lookup and where the found location goes', () => {
    expect(text()).toContain('kept for one minute, in hashed form, to limit abuse')
    expect(text()).toContain('the found location is sent to our server to list care near it')
  })

  it('describes error reports as they are now sent', () => {
    expect(text()).toContain('we do not use session replay')
    expect(text()).not.toContain('content inputs are masked')
  })

  it('describes the address lookup: Geoapify, the cache and the counter', () => {
    const page = text()
    expect(page).toContain('geoapify to find it on the map')
    expect(page).toContain('for 30 days')
    expect(page).toContain('for one hour')
    expect(page).toContain('salted daily hash of your ip address')
  })

  it('shows the new update date', () => {
    expect(text()).toContain('november 28, 2026')
  })
})
