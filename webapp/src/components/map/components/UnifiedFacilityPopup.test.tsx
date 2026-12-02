// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"
import { UnifiedFacilityPopup } from "./UnifiedFacilityPopup"

const postDirectionsTapped = vi.fn()
vi.mock("../../../lib/guestEvents", () => ({ postDirectionsTapped: (...a: unknown[]) => postDirectionsTapped(...a) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement
const mount = (lat: number, lng: number, sessionId: string | null) => {
  act(() => root!.render(
    <UnifiedFacilityPopup name="General" category="hospital" address="1 St" lat={lat} lng={lng} sessionId={sessionId} />,
  ))
}
const link = () => Array.from(host.querySelectorAll("a")).find(a => a.textContent?.trim() === "Directions")

beforeEach(() => {
  postDirectionsTapped.mockReset()
  host = document.createElement("div"); document.body.appendChild(host); root = createRoot(host)
})
afterEach(() => { act(() => root?.unmount()); host.remove(); root = null })

describe("popup directions link", () => {
  it("is a plain Google Maps link that opens in a new tab", () => {
    mount(43.6, -79.3, null)
    expect(link()!.getAttribute("href")).toBe("https://www.google.com/maps/dir/?api=1&destination=43.6%2C-79.3")
    expect(link()!.getAttribute("target")).toBe("_blank")
    expect(link()!.getAttribute("rel")).toBe("noopener noreferrer")
  })

  it.each([null, "s-4"])("records the tap with session %s and leaves the link to the browser", sessionId => {
    mount(43.6, -79.3, sessionId)
    const click = new MouseEvent("click", { bubbles: true, cancelable: true })
    let prevented = true
    // read after React's handler, then stop jsdom from trying to navigate
    window.addEventListener("click", e => { prevented = e.defaultPrevented; e.preventDefault() }, { once: true })
    act(() => { link()!.dispatchEvent(click) })
    expect(prevented).toBe(false)
    expect(postDirectionsTapped).toHaveBeenCalledTimes(1)
    expect(postDirectionsTapped).toHaveBeenCalledWith(sessionId)
  })

  it("shows no link when the coordinates are unusable", () => {
    mount(NaN, -79.3, null)
    expect(link()).toBeUndefined()
  })
})
