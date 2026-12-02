// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { FeedbackControl } from './FeedbackControl'

const apiFetch = vi.fn()
vi.mock('../../lib/apiClient', () => ({ apiFetch: (...args: unknown[]) => apiFetch(...args) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const NOTE = "Please don't include names, health card numbers or other personal details."

let root: Root | null = null
let host: HTMLDivElement

beforeEach(() => {
  apiFetch.mockReset().mockResolvedValue({ ok: true })
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<FeedbackControl sessionId="s-1" messageId="m-1" />))
})

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  root = null
})

const click = async (selector: string) => {
  await act(async () => { host.querySelector<HTMLElement>(selector)!.click() })
}
const box = () => host.querySelector<HTMLInputElement>('input')
const type = (value: string) => {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  act(() => {
    setter.call(box(), value)
    box()!.dispatchEvent(new Event('input', { bubbles: true }))
  })
}
const sent = () => apiFetch.mock.calls.map(call => JSON.parse(String((call[1] as RequestInit).body)))

describe('FeedbackControl', () => {
  it('shows no comment box or note before a thumb', () => {
    expect(box()).toBeNull()
    expect(host.textContent).not.toContain(NOTE)
  })

  it.each(['[data-testid="feedback-up"]', '[data-testid="feedback-down"]'])(
    'shows the comment box and the privacy note after %s',
    async thumb => {
      await click(thumb)
      expect(box()!.placeholder).toBe('Anything else? (optional)')
      expect(host.textContent).toContain(NOTE)
    },
  )

  it('ties the note to the box for screen readers', async () => {
    await click('[data-testid="feedback-up"]')
    const noteId = box()!.getAttribute('aria-describedby')
    expect(noteId).toBeTruthy()
    expect(document.getElementById(noteId!)!.textContent).toBe(NOTE)
  })

  it('keeps the typed comment when the visitor switches thumbs', async () => {
    await click('[data-testid="feedback-down"]')
    type('  the clinic was closed  ')
    await click('[data-testid="feedback-up"]')
    expect(sent().at(-1)).toEqual({
      session_id: 's-1', message_id: 'm-1', thumb: 'up', comment: 'the clinic was closed',
    })
  })

  it('sends the comment with the chosen thumb', async () => {
    await click('[data-testid="feedback-up"]')
    type('clear and quick')
    const send = Array.from(host.querySelectorAll('button')).find(b => b.textContent === 'Send')!
    await act(async () => { send.click() })
    expect(sent().at(-1)).toMatchObject({ thumb: 'up', comment: 'clear and quick' })
  })

  it('stops saying thanks once the visitor types something not yet sent', async () => {
    await click('[data-testid="feedback-up"]')
    expect(host.querySelector('[data-testid="feedback-saved"]')).not.toBeNull()
    type('one more thing')
    expect(host.querySelector('[data-testid="feedback-saved"]')).toBeNull()
  })
})
