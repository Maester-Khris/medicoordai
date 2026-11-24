// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"
import { act } from "react"
import { createRoot, type Root } from "react-dom/client"

vi.mock("../auth/useAuth", () => ({ useAuth: () => ({ user: null }) }))
const apiFetch = vi.fn()
vi.mock("../lib/apiClient", () => ({ apiFetch: (...a: unknown[]) => apiFetch(...a) }))

import { useConversations, type ChatMessageResponse, type Session } from "./useConversations"

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

type Api = ReturnType<typeof useConversations>
let api: Api
let root: Root
let host: HTMLDivElement

function Probe() {
  api = useConversations()
  return null
}

beforeEach(() => {
  apiFetch.mockReset()
  host = document.createElement("div")
  root = createRoot(host)
  act(() => root.render(<Probe />))
})
afterEach(() => act(() => root.unmount()))

describe("sendMessage failures", () => {
  it("returns 'failed' instead of throwing on a network error", async () => {
    apiFetch.mockRejectedValue(new TypeError("Failed to fetch"))
    let result: ChatMessageResponse | "busy" | "failed" | undefined
    await act(async () => { result = await api.sendMessage("s", "hi") })
    expect(result).toBe("failed")
  })

  it("returns 'failed' on a 500", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 500 })
    let result: ChatMessageResponse | "busy" | "failed" | undefined
    await act(async () => { result = await api.sendMessage("s", "hi") })
    expect(result).toBe("failed")
  })

  it("returns 'busy' on a long 429 wait", async () => {
    apiFetch.mockResolvedValue({ ok: false, status: 429, json: async () => ({ retry_after: 120 }) })
    let result: ChatMessageResponse | "busy" | "failed" | undefined
    await act(async () => { result = await api.sendMessage("s", "hi") })
    expect(result).toBe("busy")
  })
})

describe("createSession failures", () => {
  it("returns null instead of throwing on a network error", async () => {
    apiFetch.mockRejectedValue(new TypeError("Failed to fetch"))
    let result: Session | null | undefined
    await act(async () => { result = await api.createSession("hi") })
    expect(result).toBeNull()
  })
})

describe("sendMessage answer", () => {
  const ok = { ok: true, status: 200, json: async () => ({ user_message: {}, assistant_message: {}, triage: null, question: null }) }
  const sentBody = (): Record<string, unknown> => JSON.parse((apiFetch.mock.calls[0][1] as { body: string }).body)

  it("sends the tapped answer with the message", async () => {
    apiFetch.mockResolvedValue(ok)
    await act(async () => { await api.sendMessage("s", "Yesterday.", null, { slot_type: "onset", option_id: "yesterday" }) })
    expect(sentBody()).toMatchObject({ session_id: "s", content: "Yesterday.", answer: { slot_type: "onset", option_id: "yesterday" } })
  })

  it("sends no answer key for a typed message", async () => {
    apiFetch.mockResolvedValue(ok)
    await act(async () => { await api.sendMessage("s", "hi", { lat: 1, lng: 2 }) })
    expect(Object.keys(sentBody())).not.toContain("answer")
    expect(sentBody()).toMatchObject({ lat: 1, lng: 2 })
  })

  it("keeps the answer when a busy answer makes it retry", async () => {
    apiFetch.mockResolvedValueOnce({ ok: false, status: 429, json: async () => ({ retry_after: 0 }) }).mockResolvedValue(ok)
    await act(async () => { await api.sendMessage("s", "Yesterday.", null, { slot_type: "onset", option_id: "yesterday" }) })
    const bodies = apiFetch.mock.calls.map(c => JSON.parse((c[1] as { body: string }).body))
    expect(bodies.length).toBeGreaterThanOrEqual(1)
    expect(bodies.every(b => b.answer?.option_id === "yesterday")).toBe(true)
  })
})
