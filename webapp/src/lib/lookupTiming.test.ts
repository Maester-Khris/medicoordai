import { beforeEach, describe, expect, it, vi } from "vitest"
import { markLookup, takeLookupDuration } from "./lookupTiming"

describe("lookup timing", () => {
  beforeEach(() => { takeLookupDuration(1, 1, 0); markLookup(0, 0, 0); takeLookupDuration(0, 0, 0) })

  it("gives nothing without a submitted lookup, so a reload or a shared link is not counted", () => {
    expect(takeLookupDuration(43.65, -79.38, 100)).toBeNull()
  })

  it("gives the time once for the submitted point", () => {
    markLookup(43.65, -79.38, 1000)
    expect(takeLookupDuration(43.65, -79.38, 2400)).toBe(1400)
    expect(takeLookupDuration(43.65, -79.38, 3000)).toBeNull()
  })

  it("keeps the mark while another point is on screen", () => {
    markLookup(43.65, -79.38, 1000)
    expect(takeLookupDuration(43.7, -79.4, 1500)).toBeNull()
    expect(takeLookupDuration(43.65, -79.38, 2000)).toBe(1000)
  })

  it("matches the rounded point from the page address with the unrounded one", () => {
    markLookup(43.6532111, -79.3832222, 0)
    expect(takeLookupDuration(43.6532, -79.3832, 5)).toBe(5)
  })

  it("uses the browser clock by default", () => {
    vi.spyOn(performance, "now").mockReturnValue(900)
    markLookup(43.65, -79.38, 100)
    expect(takeLookupDuration(43.65, -79.38)).toBe(800)
    vi.restoreAllMocks()
  })
})
