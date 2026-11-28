// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { useNextActions, type NextActionHandlers } from "./useNextActions"

const openDirections = vi.fn()
const postDirectionsTapped = vi.fn()
vi.mock("../lib/directions", () => ({ openDirections: (...a: unknown[]) => openDirections(...a) }))
vi.mock("../lib/guestEvents", () => ({ postDirectionsTapped: (...a: unknown[]) => postDirectionsTapped(...a) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let api: NextActionHandlers

function Probe({ sessionId }: { sessionId: string | null }) {
  api = useNextActions(sessionId)
  return null
}
const render = (sessionId: string | null) => act(() => root!.render(<Probe sessionId={sessionId} />))

beforeEach(() => {
  openDirections.mockReset().mockReturnValue(true)
  postDirectionsTapped.mockReset()
  root = createRoot(document.createElement("div"))
})
afterEach(() => { act(() => root?.unmount()); root = null })

describe("useNextActions", () => {
  it("opens Maps first, while still inside the tap, then records it", () => {
    render("s-1")
    expect(api.getDirections("X", 43.6, -79.3)).toBe(true)
    expect(postDirectionsTapped).toHaveBeenCalledWith("s-1")
    expect(openDirections.mock.invocationCallOrder[0]).toBeLessThan(postDirectionsTapped.mock.invocationCallOrder[0])
  })

  it("records nothing when Maps could not be opened", () => {
    openDirections.mockReturnValue(false)
    render("s-1")
    expect(api.getDirections("X", NaN, NaN)).toBe(false)
    expect(postDirectionsTapped).not.toHaveBeenCalled()
  })

  it("does not credit a tap to the previous chat after a new conversation", () => {
    render("s-1")
    render(null)
    api.getDirections("X", 43.6, -79.3)
    expect(postDirectionsTapped).toHaveBeenCalledWith(null)
  })
})
