// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { CollapsedChatEntry } from './CollapsedChatEntry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null

function mount(onOpen: () => void): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(<CollapsedChatEntry onOpen={onOpen} />))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('CollapsedChatEntry', () => {
  it('offers exactly one real button labelled for opening the conversation', () => {
    const el = mount(() => {})
    const buttons = el.querySelectorAll('button')
    expect(buttons).toHaveLength(1)
    const button = buttons[0]
    expect(button.getAttribute('aria-label')).toBe('Open conversation')
    expect(button.disabled).toBe(false)
    expect(button.tabIndex).toBeGreaterThanOrEqual(0)
  })

  it('shows the word Chat', () => {
    expect(mount(() => {}).textContent).toContain('Chat')
  })

  it('calls onOpen once when the button is clicked', () => {
    const onOpen = vi.fn()
    const el = mount(onOpen)
    act(() => el.querySelector('button')!.click())
    expect(onOpen).toHaveBeenCalledTimes(1)
  })
})
