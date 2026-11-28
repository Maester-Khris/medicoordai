// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { HOVER_CLOSE_DELAY_MS, closeUnlessHovered } from "./hoverPopup"

function popup(hovered: boolean) {
  const element = document.createElement("div")
  let over = hovered
  element.matches = (selector: string) => selector === ":hover" && over
  return {
    element,
    leave: () => { over = false; element.dispatchEvent(new Event("mouseleave")) },
    marker: { getPopup: () => ({ getElement: () => element }), closePopup: vi.fn() },
  }
}

describe("closeUnlessHovered", () => {
  beforeEach(() => { vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it("waits long enough for the pointer to reach the popup, then closes it", () => {
    const p = popup(false)
    closeUnlessHovered(p.marker, () => false)
    expect(p.marker.closePopup).not.toHaveBeenCalled()
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY_MS)
    expect(p.marker.closePopup).toHaveBeenCalledTimes(1)
  })

  it("keeps the popup open while the pointer is on it, and closes after it leaves", () => {
    const p = popup(true)
    closeUnlessHovered(p.marker, () => false)
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY_MS * 4)
    expect(p.marker.closePopup).not.toHaveBeenCalled()
    p.leave()
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY_MS)
    expect(p.marker.closePopup).toHaveBeenCalledTimes(1)
  })

  it("leaves a popup that was pinned in the meantime", () => {
    const p = popup(false)
    let pinned = false
    closeUnlessHovered(p.marker, () => pinned)
    pinned = true
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY_MS)
    expect(p.marker.closePopup).not.toHaveBeenCalled()
  })

  it("can be cancelled when the pointer returns to the marker", () => {
    const p = popup(false)
    const cancel = closeUnlessHovered(p.marker, () => false)
    cancel()
    vi.advanceTimersByTime(HOVER_CLOSE_DELAY_MS)
    expect(p.marker.closePopup).not.toHaveBeenCalled()
  })
})
