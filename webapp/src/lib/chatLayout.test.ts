import { describe, expect, it } from 'vitest'
import { initialChatOpen } from './chatLayout'

describe('initialChatOpen', () => {
  it('starts collapsed (map-first) for a lookup arrival', () => {
    expect(initialChatOpen({ lat: 43.65, lng: -79.38 })).toBe(false)
  })

  it('starts open when there is no lookup pin, including a garbage one that parsed to null', () => {
    expect(initialChatOpen(null)).toBe(true)
  })
})
