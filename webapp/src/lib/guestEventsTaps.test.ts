import { beforeEach, describe, expect, it, vi } from "vitest"

const apiFetch = vi.fn()
const getConfig = vi.fn()
vi.mock("./apiClient", () => ({ apiFetch: (...args: unknown[]) => apiFetch(...args) }))
vi.mock("./config", () => ({ getConfig: () => getConfig() }))

import { postCallEmergencyTapped, postDirectionsTapped, postLookupShown } from "./guestEvents"

const sent = () => apiFetch.mock.calls.map(call => JSON.parse(String((call[1] as RequestInit).body)))

describe.each([
  ["directions_tapped", postDirectionsTapped],
  ["call_911_tapped", postCallEmergencyTapped],
])("%s", (type, post) => {
  beforeEach(() => {
    apiFetch.mockReset().mockResolvedValue({ ok: true })
    getConfig.mockReset().mockResolvedValue({ demo_mode: true })
  })

  it("is sent on every tap with its chat session", async () => {
    await post("s-1")
    await post("s-1")
    expect(sent()).toEqual([{ type, session_id: "s-1" }, { type, session_id: "s-1" }])
  })

  it("is kept alive so that opening the dialer does not cancel it", async () => {
    await post("s-1")
    expect((apiFetch.mock.calls[0][1] as RequestInit).keepalive).toBe(true)
  })

  it("leaves the session out when there is none", async () => {
    await post(null)
    expect(sent()).toEqual([{ type }])
  })

  it("sends nothing outside demo mode and never throws", async () => {
    getConfig.mockResolvedValue({ demo_mode: false })
    await post("s-1")
    expect(apiFetch).not.toHaveBeenCalled()
    getConfig.mockRejectedValue(new Error("offline"))
    await expect(post("s-1")).resolves.toBeUndefined()
  })
})

describe("lookup_shown", () => {
  beforeEach(() => {
    apiFetch.mockReset().mockResolvedValue({ ok: true })
    getConfig.mockReset().mockResolvedValue({ demo_mode: true })
  })

  it("sends a whole number of milliseconds within the accepted range, and no session", async () => {
    await postLookupShown(812.6)
    await postLookupShown(999999)
    await postLookupShown(-1)
    expect(sent()).toEqual([813, 120000, 0].map(duration_ms => ({ type: "lookup_shown", duration_ms })))
  })

  it("sends nothing outside demo mode and never throws", async () => {
    getConfig.mockResolvedValue({ demo_mode: false })
    await postLookupShown(10)
    expect(apiFetch).not.toHaveBeenCalled()
    getConfig.mockRejectedValue(new Error("offline"))
    await expect(postLookupShown(10)).resolves.toBeUndefined()
  })
})
