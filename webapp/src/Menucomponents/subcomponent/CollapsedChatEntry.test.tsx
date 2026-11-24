// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { CollapsedChatEntry } from './CollapsedChatEntry'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null

function mount(
  onOpen: () => void,
  onAddressChange?: (result: { lat: number; lng: number; label: string }) => void,
  currentLabel?: string | null,
  focusOnMount = false,
): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(
    <CollapsedChatEntry
      onOpen={onOpen}
      onAddressChange={onAddressChange}
      currentLabel={currentLabel}
      focusOnMount={focusOnMount}
    />,
  ))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.unstubAllGlobals()
})

describe('CollapsedChatEntry', () => {
  it('offers the Open conversation button and the Change address button on the rail', () => {
    const el = mount(() => {}, () => {})
    const openBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Open conversation"]')
    const addrBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Change address"]')
    expect(openBtn).not.toBeNull()
    expect(openBtn!.disabled).toBe(false)
    expect(openBtn!.tabIndex).toBeGreaterThanOrEqual(0)
    expect(addrBtn).not.toBeNull()
    expect(addrBtn!.disabled).toBe(false)
  })

  it('shows the word Chat', () => {
    expect(mount(() => {}).textContent).toContain('Chat')
  })

  it('calls onOpen once when the chat button is clicked', () => {
    const onOpen = vi.fn()
    const el = mount(onOpen)
    act(() => el.querySelector<HTMLButtonElement>('button[aria-label="Open conversation"]')!.click())
    expect(onOpen).toHaveBeenCalledTimes(1)
  })

  it('opens an address input popover when Change address is clicked and updates the map without reloading on submit', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn().mockResolvedValue(
        new Response(JSON.stringify({ lat: 43.7001, lng: -79.4163, label: 'Yonge & Eglinton, Toronto' }), { status: 200 }),
      ),
    )
    const onAddressChange = vi.fn()
    const el = mount(() => {}, onAddressChange, 'Danforth Ave, Toronto')

    const addrBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Change address"]')!
    act(() => addrBtn.click())

    const input = el.querySelector<HTMLInputElement>('input[aria-label="New address or neighbourhood"]')
    expect(input).not.toBeNull()

    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    await act(async () => {
      setter.call(input!, 'Yonge and Eglinton')
      input!.dispatchEvent(new Event('input', { bubbles: true }))
    })

    const form = el.querySelector('form')!
    await act(async () => {
      form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })

    expect(onAddressChange).toHaveBeenCalledWith({
      lat: 43.7001,
      lng: -79.4163,
      label: 'Yonge & Eglinton, Toronto',
    })
    // Popover closes after successful address update
    expect(el.querySelector('input[aria-label="New address or neighbourhood"]')).toBeNull()
  })

  it('hides the Change address button when lookup is not available', () => {
    const el = mount(() => {})
    expect(el.querySelector('button[aria-label="Change address"]')).toBeNull()
    expect(el.querySelector('button[aria-label="Open conversation"]')).not.toBeNull()
  })

  it('closes the popover on Escape and returns focus to the Change address button', () => {
    const el = mount(() => {}, () => {})
    const addrBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Change address"]')!
    act(() => addrBtn.click())
    const input = el.querySelector<HTMLInputElement>('input[aria-label="New address or neighbourhood"]')!
    act(() => {
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))
    })
    expect(el.querySelector('input[aria-label="New address or neighbourhood"]')).toBeNull()
    expect(document.activeElement).toBe(addrBtn)
  })

  it('drops an earlier lookup error when the popover is reopened', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 'not_found' }), { status: 404 })))
    const el = mount(() => {}, () => {})
    const addrBtn = el.querySelector<HTMLButtonElement>('button[aria-label="Change address"]')!
    act(() => addrBtn.click())
    const input = el.querySelector<HTMLInputElement>('input[aria-label="New address or neighbourhood"]')!
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
    await act(async () => {
      setter.call(input, 'nowhere')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await act(async () => {
      el.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
    })
    expect(el.querySelector('[role="alert"]')).not.toBeNull()
    act(() => addrBtn.click())
    act(() => addrBtn.click())
    expect(el.querySelector('[role="alert"]')).toBeNull()
  })

  it('moves focus to the Open conversation button on mount when asked', () => {
    const el = mount(() => {}, () => {}, null, true)
    expect(document.activeElement).toBe(el.querySelector('button[aria-label="Open conversation"]'))
  })
})
