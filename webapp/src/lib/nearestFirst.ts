import type { NearbyFacility } from '../../../shared/types'
import type { CategoryFilter } from '../components/map/config/categories'

/** How many places a lookup arrival shows initially, each with its popup open. */
export const NEAREST_LIMIT = 3
/** Granular steps when the visitor presses "Show more nearby": 3 -> 5 -> 10, then exit to all within 10 km. */
export const NEAREST_LIMIT_STEPS = [3, 5, 10] as const
/** The search starts at the first radius and widens only until the requested limit of places is found. */
export const RADIUS_STEPS_M = [2000, 5000, 10000] as const
/** Same cap as the lookup input, so a label can never be longer than what was typed. */
const MAX_LABEL_LENGTH = 120

export interface NearestSelection {
  shown: NearbyFacility[]
  radiusM: number | null
}

/** Next step in the 3 -> 5 -> 10 progression, or null when the visitor should advance to all within 10 km. */
export function nextNearestLimit(currentLimit: number): number | null {
  const idx = NEAREST_LIMIT_STEPS.indexOf(currentLimit as (typeof NEAREST_LIMIT_STEPS)[number])
  if (idx === -1 || idx + 1 >= NEAREST_LIMIT_STEPS.length) return null
  return NEAREST_LIMIT_STEPS[idx + 1]
}

// Sorting by distance and then by id makes the result independent of the order the API returns.
function byDistance(a: NearbyFacility, b: NearbyFacility): number {
  return a.distance_m - b.distance_m || a.facility_id.localeCompare(b.facility_id)
}

/** The nearest places of one type, and the smallest radius step that holds `limit` of them. */
export function selectNearest(
  results: NearbyFacility[],
  category: CategoryFilter,
  limit: number = NEAREST_LIMIT,
): NearestSelection {
  if (results.length === 0) return { shown: [], radiusM: null }
  const sorted = results
    .filter(f => category === 'all' || f.category === category)
    .sort(byDistance)
  const lastStep = RADIUS_STEPS_M[RADIUS_STEPS_M.length - 1]
  for (const radiusM of RADIUS_STEPS_M) {
    const inside = sorted.filter(f => f.distance_m <= radiusM)
    if (inside.length >= limit || radiusM === lastStep) {
      return { shown: inside.slice(0, limit), radiusM }
    }
  }
  return { shown: [], radiusM: lastStep }
}

export function countByCategory(results: NearbyFacility[]): Record<CategoryFilter, number> {
  const counts: Record<CategoryFilter, number> = { all: results.length, hospital: 0, ambulatory: 0, residential: 0 }
  for (const f of results) {
    if (f.category === 'hospital' || f.category === 'ambulatory' || f.category === 'residential') counts[f.category] += 1
  }
  return counts
}

/** The place name passed in navigation state by the lookup box; anything else is treated as no label. */
export function readPinLabel(state: unknown): string | null {
  if (typeof state !== 'object' || state === null || !('label' in state)) return null
  const { label } = state as { label: unknown }
  if (typeof label !== 'string') return null
  const trimmed = label.trim()
  return trimmed === '' ? null : trimmed.slice(0, MAX_LABEL_LENGTH)
}
