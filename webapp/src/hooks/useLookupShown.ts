import { useEffect } from "react"
import { postLookupShown } from "../lib/guestEvents"
import type { LookupAnchor } from "../lib/lookupAnchor"
import { takeLookupDuration } from "../lib/lookupTiming"

export function useLookupShown(
  anchor: LookupAnchor | null,
  atLookupPin: boolean,
  loading: boolean,
  shownCount: number,
): void {
  useEffect(() => {
    if (anchor === null || !atLookupPin || loading) return
    // The first settled search uses up the timing even when it shows nothing: places that appear
    // after a later filter or radius change would otherwise report the visitor's own pause.
    const duration = takeLookupDuration(anchor.lat, anchor.lng)
    if (duration !== null && shownCount > 0) void postLookupShown(duration)
  }, [anchor, atLookupPin, loading, shownCount])
}
