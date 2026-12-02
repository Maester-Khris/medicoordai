import { useCallback, useRef, useState } from "react"
import type { GeocodeResult } from "@shared/types"
import { GeocodeApiError, postGeocode } from "../lib/geocode"
import { markLookup } from "../lib/lookupTiming"

export type GeocodeStatus = "idle" | "loading" | "error"

export interface UseGeocodeResult {
  status: GeocodeStatus
  error: GeocodeApiError | null
  submit: (text: string) => Promise<GeocodeResult | null>
}

export function useGeocode(): UseGeocodeResult {
  const [status, setStatus] = useState<GeocodeStatus>("idle")
  const [error, setError] = useState<GeocodeApiError | null>(null)
  // Guard with a ref because React state does not update synchronously within the same tick.
  const inFlightRef = useRef(false)

  const submit = useCallback(async (text: string): Promise<GeocodeResult | null> => {
    if (inFlightRef.current) return null
    inFlightRef.current = true
    setError(null)
    setStatus("loading")
    const startedAt = performance.now()
    try {
      const result = await postGeocode(text)
      markLookup(result.lat, result.lng, startedAt)
      setStatus("idle")
      return result
    } catch (err) {
      const apiError = err instanceof GeocodeApiError ? err : new GeocodeApiError("unavailable")
      setError(apiError)
      setStatus("error")
      return null
    } finally {
      inFlightRef.current = false
    }
  }, [])

  return { status, error, submit }
}
