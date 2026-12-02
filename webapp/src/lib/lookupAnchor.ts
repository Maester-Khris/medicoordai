/** Radius a lookup arrival starts with. Must be one of PROXIMITY_OPTIONS (tested). */
export const LOOKUP_PROXIMITY = '10 km'

export interface LookupAnchor {
  lat: number
  lng: number
}

function readCoord(params: URLSearchParams, key: string, limit: number): number | null {
  const raw = params.get(key)
  if (raw === null || raw.trim() === '') return null
  const value = Number(raw)
  return Number.isFinite(value) && Math.abs(value) <= limit ? value : null
}

/** The map pin passed by the landing page lookup, or null for anything missing or out of range. */
export function parseLookupAnchor(search: string): LookupAnchor | null {
  const params = new URLSearchParams(search)
  const lat = readCoord(params, 'lat', 90)
  const lng = readCoord(params, 'lng', 180)
  return lat === null || lng === null ? null : { lat, lng }
}

export function readLookupAnchor(): LookupAnchor | null {
  if (typeof window === 'undefined') return null
  return parseLookupAnchor(window.location.search)
}

/** 4 decimals is about 11 m: enough for the map, and the typed address never reaches the URL. */
export function lookupUrl(lat: number, lng: number): string {
  return `/app?lat=${lat.toFixed(4)}&lng=${lng.toFixed(4)}`
}
