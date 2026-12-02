// @vitest-environment jsdom
import { beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot } from "react-dom/client"
import { useGeocode, type UseGeocodeResult } from "./useGeocode"

const postGeocode = vi.fn()
const markLookup = vi.fn()
vi.mock("../lib/geocode", () => ({
  postGeocode: (...a: unknown[]) => postGeocode(...a),
  GeocodeApiError: class extends Error { constructor(public code: string) { super(code) } },
}))
vi.mock("../lib/lookupTiming", () => ({ markLookup: (...a: unknown[]) => markLookup(...a) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let api: UseGeocodeResult
function Probe() { api = useGeocode(); return null }

describe("useGeocode timing", () => {
  beforeEach(() => {
    postGeocode.mockReset(); markLookup.mockReset()
    act(() => createRoot(document.createElement("div")).render(<Probe />))
  })

  it("marks the found point with the time the address was submitted", async () => {
    let clock = 500
    vi.spyOn(performance, "now").mockImplementation(() => clock)
    postGeocode.mockImplementation(async () => { clock = 1700; return { lat: 43.65, lng: -79.38, label: "x" } })
    await act(async () => { await api.submit("yonge") })
    expect(markLookup).toHaveBeenCalledWith(43.65, -79.38, 500)
    vi.restoreAllMocks()
  })

  it("marks nothing when the lookup fails", async () => {
    postGeocode.mockRejectedValue(new Error("down"))
    await act(async () => { await api.submit("nowhere") })
    expect(markLookup).not.toHaveBeenCalled()
  })
})
