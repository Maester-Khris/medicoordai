import { apiFetch } from "../lib/apiClient"
import type { MapNavRequest, MapNavResponse } from "@shared/types"

export type MapNavErrorCode = "network" | "busy" | "disabled" | "server" | "timeout"

export class MapNavApiError extends Error {
  code: MapNavErrorCode
  constructor(code: MapNavErrorCode) {
    super(`Map navigation request failed: ${code}`)
    this.name = "MapNavApiError"
    this.code = code
  }
}

export const MAP_PLAN_TIMEOUT_MS = 8000 // a guess, tune after the shadow run

export async function postMapPlan(req: MapNavRequest, signal: AbortSignal): Promise<MapNavResponse> {
  const controller = new AbortController()
  const combinedSignal = controller.signal

  const timeoutId = setTimeout(() => {
    controller.abort()
  }, MAP_PLAN_TIMEOUT_MS)

  let callerAborted = false
  const onAbort = () => {
    callerAborted = true
    controller.abort()
  }

  signal.addEventListener("abort", onAbort)

  try {
    const res = await apiFetch("/map/plan", {
      method: "POST",
      body: JSON.stringify(req),
      signal: combinedSignal,
    })

    if (res.status === 200) {
      try {
        return (await res.json()) as MapNavResponse
      } catch {
        throw new MapNavApiError("server")
      }
    }

    if (res.status === 404) {
      throw new MapNavApiError("disabled")
    }

    if (res.status === 429) {
      throw new MapNavApiError("busy")
    }

    throw new MapNavApiError("server")
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") {
      if (callerAborted) {
        throw error
      }
      throw new MapNavApiError("timeout")
    }
    if (error instanceof MapNavApiError) {
      throw error
    }
    throw new MapNavApiError("network")
  } finally {
    clearTimeout(timeoutId)
    signal.removeEventListener("abort", onAbort)
  }
}
