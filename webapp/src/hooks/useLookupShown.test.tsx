// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { useLookupShown } from "./useLookupShown"
import { markLookup } from "../lib/lookupTiming"
import type { LookupAnchor } from "../lib/lookupAnchor"

const postLookupShown = vi.fn()
vi.mock("../lib/guestEvents", () => ({ postLookupShown: (...a: unknown[]) => postLookupShown(...a) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const FIRST: LookupAnchor = { lat: 43.65, lng: -79.38 }
const SECOND: LookupAnchor = { lat: 43.77, lng: -79.25 }
interface Props { anchor: LookupAnchor | null; atPin: boolean; loading: boolean; count: number }
function Probe({ anchor, atPin, loading, count }: Props) {
  useLookupShown(anchor, atPin, loading, count)
  return null
}
let root: Root
const render = (p: Props) => act(() => root.render(<Probe {...p} />))
const ready = { atPin: true, loading: false, count: 3 }

describe("useLookupShown", () => {
  beforeEach(() => { postLookupShown.mockReset(); root = createRoot(document.createElement("div")) })

  it("sends once, only when the search has settled with places on screen", () => {
    markLookup(FIRST.lat, FIRST.lng, performance.now())
    render({ anchor: FIRST, ...ready, loading: true })
    render({ anchor: FIRST, ...ready, atPin: false })
    expect(postLookupShown).not.toHaveBeenCalled()
    render({ anchor: FIRST, ...ready })
    render({ anchor: FIRST, ...ready, count: 5 })
    expect(postLookupShown).toHaveBeenCalledTimes(1)
    expect(postLookupShown.mock.calls[0][0]).toBeGreaterThanOrEqual(0)
  })

  it("waits for the new address while the old places are still on screen", () => {
    render({ anchor: FIRST, ...ready })
    markLookup(SECOND.lat, SECOND.lng, performance.now())
    render({ anchor: FIRST, ...ready, count: 4 })   // geocode done, map not moved yet
    render({ anchor: SECOND, ...ready, atPin: false })
    render({ anchor: SECOND, ...ready, loading: true, count: 0 })
    expect(postLookupShown).not.toHaveBeenCalled()
    render({ anchor: SECOND, ...ready })
    expect(postLookupShown).toHaveBeenCalledTimes(1)
  })

  // Otherwise places that appear after a later filter or radius change would report the visitor's own pause.
  it("uses up the timing when the first settled search shows nothing", () => {
    markLookup(FIRST.lat, FIRST.lng, performance.now())
    render({ anchor: FIRST, ...ready, count: 0 })
    render({ anchor: FIRST, ...ready, loading: true, count: 0 })
    render({ anchor: FIRST, ...ready })
    expect(postLookupShown).not.toHaveBeenCalled()
  })

  it("counts the same address again when it is submitted again", () => {
    markLookup(FIRST.lat, FIRST.lng, performance.now())
    render({ anchor: FIRST, ...ready })
    markLookup(FIRST.lat, FIRST.lng, performance.now())
    render({ anchor: { ...FIRST }, ...ready })
    expect(postLookupShown).toHaveBeenCalledTimes(2)
  })

  it("sends nothing without a submitted lookup or without an anchor", () => {
    render({ anchor: FIRST, ...ready })
    render({ anchor: null, ...ready })
    expect(postLookupShown).not.toHaveBeenCalled()
  })
})
