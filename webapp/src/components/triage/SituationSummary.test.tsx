// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { SituationSummary } from '../../../../shared/types'
import { SituationSummaryBlock } from './SituationSummary'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const URL = 'https://ctas-phctas.ca/wp-content/uploads/2018/05/participant_manual_v2.5b_november_2013_0.pdf#page=22'
const CLOSING = 'Based on what you shared, we assessed this as urgent.'

const VERIFIED: SituationSummary = {
  kind: 'verified',
  severity: 'urgent',
  evidence: [{
    quote: 'chest pain that started',
    source: 'CTAS Participant Manual v2.5b, page 22 of the PDF, “Moderate respiratory distress”',
    source_url: URL,
    source_note: null,
    claim: 'So we looked at the warning signs for: Chest pain (cardiac features)',
    element_id: '003.2',
  }],
  closing: CLOSING,
}

let root: Root | null = null
let host: HTMLDivElement | null = null

function mount(summary: SituationSummary, onLinkTap?: (elementId: string) => void): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<SituationSummaryBlock summary={summary} onLinkTap={onLinkTap} />))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('SituationSummaryBlock', () => {
  it('shows the heading for a verified summary and for the fallback', () => {
    expect(mount(VERIFIED).textContent).toContain('What we understood from what you shared')
    act(() => root?.unmount()); host?.remove()
    const fallback: SituationSummary = { ...VERIFIED, kind: 'fallback', evidence: [] }
    expect(mount(fallback).textContent).toContain('What we understood from what you shared')
  })

  it('shows the quote, then the source, then the claim, then the closing line (cite, then claim)', () => {
    const text = mount(VERIFIED).textContent ?? ''
    const order = ['chest pain that started', 'CTAS Participant Manual v2.5b, page 22', 'So we looked at the warning signs', CLOSING]
      .map(part => text.indexOf(part))
    expect(order.every(i => i >= 0)).toBe(true)
    expect([...order].sort((a, b) => a - b)).toEqual(order)
  })

  it('renders the quote as a blockquote', () => {
    expect(mount(VERIFIED).querySelector('blockquote')?.textContent).toContain('chest pain that started')
  })

  it('renders a verified page as a safe external link', () => {
    const link = mount(VERIFIED).querySelector('a')
    expect(link?.getAttribute('href')).toBe(URL)
    expect(link?.getAttribute('target')).toBe('_blank')
    expect(link?.getAttribute('rel')).toContain('noopener')
    expect(link?.getAttribute('rel')).toContain('noreferrer')
    expect(link?.textContent).toBe('Open the manual page')
  })

  it('shows the citation text and no link when there is no verified page', () => {
    const summary: SituationSummary = {
      ...VERIFIED,
      evidence: [{ ...VERIFIED.evidence[0], source_url: null, source: 'CTAS Participant Manual v2.5b (Nov 2013), p.18, “Shock”' }],
    }
    const el = mount(summary)
    expect(el.querySelector('a')).toBeNull()
    expect(el.textContent).toContain('p.18, “Shock”')
  })

  it('shows the source note when there is one', () => {
    const note = 'From the COT 2012 document, no online reference yet'
    const summary: SituationSummary = { ...VERIFIED, evidence: [{ ...VERIFIED.evidence[0], source_url: null, source_note: note }] }
    expect(mount(summary).textContent).toContain(note)
  })

  it('shows only the closing line for the fallback, with no quote', () => {
    const el = mount({ ...VERIFIED, kind: 'fallback', evidence: [] })
    expect(el.querySelector('blockquote')).toBeNull()
    expect(el.textContent).toContain(CLOSING)
  })

  it('ends with the closing line, also for emergent', () => {
    const closing = 'Based on what you shared, we assessed this as emergent. Please call 911 now.'
    const text = mount({ ...VERIFIED, severity: 'emergent', closing }).textContent ?? ''
    expect(text.trimEnd().endsWith(closing)).toBe(true)
  })

  it('renders markup in a quote as plain text, never as HTML', () => {
    const quote = '<img src=x onerror=alert(1)> chest pain'
    const el = mount({ ...VERIFIED, evidence: [{ ...VERIFIED.evidence[0], quote }] })
    expect(el.querySelector('img')).toBeNull()
    expect(el.textContent).toContain(quote)
  })

  it('reports the element id when the manual link is tapped, and only then', () => {
    const onLinkTap = vi.fn()
    const el = mount(VERIFIED, onLinkTap)
    expect(onLinkTap).not.toHaveBeenCalled()
    act(() => { el.querySelector('a')!.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true })) })
    expect(onLinkTap).toHaveBeenCalledExactlyOnceWith('003.2')
  })

  it('renders without a tap handler', () => {
    expect(mount(VERIFIED).querySelector('a')).not.toBeNull()
  })
})
