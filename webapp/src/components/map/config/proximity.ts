export interface ProximityOption {
  value:   string
  label:   string
  radiusM: number
}

export const PROXIMITY_OPTIONS: ProximityOption[] = [
  { value: '10 km',  label: '10 km',  radiusM: 10000 },
  { value: '25 km',  label: '25 km',  radiusM: 25000 },
  { value: '50+ km', label: '50+ km', radiusM: 50000 },
]

/** The smallest preset that covers a radius (a custom 5 km is queried at 10 km); the largest when none does. */
export function coveringPreset(radiusKm: number): ProximityOption {
  return PROXIMITY_OPTIONS.find(opt => opt.radiusM >= radiusKm * 1000) ?? PROXIMITY_OPTIONS[PROXIMITY_OPTIONS.length - 1]
}

/** A dropdown value as kilometres; 'all' is no limit. */
export function radiusKmForOption(value: string): number | null {
  const option = PROXIMITY_OPTIONS.find(opt => opt.value === value)
  return option ? option.radiusM / 1000 : null
}

/** True when the radius is a custom one (not 10, 25 or 50 km). */
export function isCustomRadius(radiusKm: number | null): radiusKm is number {
  return radiusKm !== null && coveringPreset(radiusKm).radiusM !== radiusKm * 1000
}
