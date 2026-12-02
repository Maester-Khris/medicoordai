import { lookupUrl } from "./lookupAnchor"

let pending: { url: string; startedAt: number } | null = null

export function markLookup(lat: number, lng: number, startedAt: number): void {
  pending = { url: lookupUrl(lat, lng), startedAt }
}

export function takeLookupDuration(lat: number, lng: number, now: number = performance.now()): number | null {
  if (pending === null || pending.url !== lookupUrl(lat, lng)) return null
  const duration = now - pending.startedAt
  pending = null
  return duration
}
