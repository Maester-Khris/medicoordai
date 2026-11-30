// @vitest-environment jsdom
import { describe, expect, it, vi } from 'vitest'
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'

const H = vi.hoisted(() => ({ handlers: undefined as undefined | { click?: () => void } }))
vi.mock('react-leaflet', () => ({
  Marker: (props: { children: ReactNode; eventHandlers?: { click?: () => void } }) => { H.handlers = props.eventHandlers; return null },
  Tooltip: () => null,
}))

import { LookupPin } from './LookupPin'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

describe('LookupPin', () => {
  // Without its own click listener Leaflet hands the tap to the map, which replaces the pin and leaves the view.
  it('takes the tap itself', () => {
    const root = createRoot(document.createElement('div'))
    act(() => root.render(<LookupPin lat={1} lng={2} label={null} />))
    expect(H.handlers?.click).toBeTypeOf('function')
    act(() => root.unmount())
  })
})
