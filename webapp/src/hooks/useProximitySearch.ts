import { useState, useEffect, useMemo } from 'react'
import type { FacilityCategory, NearbyFacility, NearbyRequest, UserAnchor } from '../../../shared/types'
import { PROXIMITY_OPTIONS } from '../components/map/config/proximity'

const BASE_URL = import.meta.env.VITE_API_BASE_URL ?? 'http://localhost:8000'

interface UseProximitySearchResult {
  results: NearbyFacility[]
  loading: boolean
  error:   string | null
}

export function useProximitySearch(
  anchor:         UserAnchor,
  proximity:      string,
  categoryFilter: string,   // 'all' | 'hospital' | 'ambulatory' | 'residential'
  // A radius that is not a preset (a map plan's 5 km): `proximity` is the preset that covers it, so the
  // query still runs, and the results are cut to this distance here instead of skipping the query.
  maxDistanceKm: number | null = null,
): UseProximitySearchResult {
  const [loaded, setLoaded] = useState<{ key: string; data: NearbyFacility[] }>({ key: '', data: [] })
  const radiusM = PROXIMITY_OPTIONS.find(opt => opt.value === proximity)?.radiusM
  // Loading from the first render when a radius is asked for, so no empty result is shown before the fetch starts.
  const [loading, setLoading] = useState(radiusM !== undefined)
  const [error, setError]     = useState<string | null>(null)
  // Results belong to the request that fetched them, so a new anchor never shows the old anchor's places.
  const requestKey = `${anchor.lat},${anchor.lng},${anchor.source},${radiusM},${categoryFilter}`

  useEffect(() => {
    if (radiusM === undefined) {
      setLoaded({ key: '', data: [] })
      setLoading(false)
      setError(null)
      return
    }

    let cancelled = false
    setLoading(true)
    setError(null)

    // POST with the point in the body: coordinates never go in a URL, so no access log keeps them.
    const body: NearbyRequest = { lat: anchor.lat, lng: anchor.lng, radius_m: radiusM }
    if (categoryFilter !== 'all') body.category = categoryFilter as FacilityCategory

    fetch(`${BASE_URL}/facilities/nearby`, {
      method:  'POST',
      headers: { 'Content-Type': 'application/json' },
      body:    JSON.stringify(body),
    })
      .then(res => {
        if (!res.ok) throw new Error(`Proximity search failed (${res.status})`)
        return res.json() as Promise<NearbyFacility[]>
      })
      .then(data => {
        if (!cancelled) {
          setLoaded({ key: requestKey, data })
          setLoading(false)
        }
      })
      .catch(err => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : 'Unknown error')
          setLoaded({ key: requestKey, data: [] })
          setLoading(false)
        }
      })

    return () => { cancelled = true }
  }, [anchor.lat, anchor.lng, anchor.source, radiusM, categoryFilter, requestKey])
  // anchor.source: re-query when anchor type changes (GPS → pin at same coords = different intent)
  // categoryFilter: re-query when category chip changes so the DB pre-filters per category

  const current = loaded.key === requestKey
  const results = useMemo(() => {
    const data = current ? loaded.data : []
    return maxDistanceKm === null ? data : data.filter(r => r.distance_m / 1000 <= maxDistanceKm)
  }, [current, loaded.data, maxDistanceKm])
  return {
    results,
    loading: radiusM !== undefined && (loading || !current),
    error,
  }
}
