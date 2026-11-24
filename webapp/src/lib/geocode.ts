import type { GeocodeErrorCode, GeocodeResult } from "@shared/types"

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000"

const GEOCODE_ERROR_CODES: ReadonlySet<string> = new Set<GeocodeErrorCode>([
  "not_found",
  "busy",
  "daily_cap",
  "disabled",
  "unavailable",
])

function isGeocodeErrorCode(value: unknown): value is GeocodeErrorCode {
  return typeof value === "string" && GEOCODE_ERROR_CODES.has(value)
}

export class GeocodeApiError extends Error {
  code: GeocodeErrorCode | "network"
  retryAfter?: number

  constructor(code: GeocodeErrorCode | "network", retryAfter?: number) {
    super(`Geocode request failed: ${code}`)
    this.name = "GeocodeApiError"
    this.code = code
    if (retryAfter !== undefined) {
      this.retryAfter = retryAfter
    }
  }
}

export async function postGeocode(text: string): Promise<GeocodeResult> {
  let res: Response
  try {
    res = await fetch(`${BASE_URL}/geocode`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    })
  } catch {
    throw new GeocodeApiError("network")
  }

  if (res.status === 200) {
    return (await res.json()) as GeocodeResult
  }

  let body: unknown = null
  try {
    body = await res.json()
  } catch {
    body = null
  }

  if (res.status === 422) {
    throw new GeocodeApiError("not_found")
  }

  const record = typeof body === "object" && body !== null
    ? (body as Record<string, unknown>)
    : null
  const code = record && isGeocodeErrorCode(record.code) ? record.code : "unavailable"
  const retryAfter = record && typeof record.retry_after === "number" && Number.isFinite(record.retry_after)
    ? record.retry_after
    : undefined

  throw new GeocodeApiError(code, retryAfter)
}
