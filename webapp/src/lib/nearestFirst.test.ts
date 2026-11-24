import { describe, expect, it } from 'vitest'
import type { NearbyFacility } from '../../../shared/types'
import {
  NEAREST_LIMIT,
  NEAREST_LIMIT_STEPS,
  RADIUS_STEPS_M,
  countByCategory,
  nextNearestLimit,
  readPinLabel,
  selectNearest,
} from './nearestFirst'

function facility(id: string, distance_m: number, category = 'ambulatory'): NearbyFacility {
  return {
    facility_id: id,
    facility_name: `Facility ${id}`,
    category,
    address: '1 Main St',
    phone: null,
    is_operational: true,
    distance_m,
    eta_walk_min: 0,
    eta_transit_min: 0,
    eta_drive_min: 0,
    wait_minutes: null,
  }
}

const ids = (list: NearbyFacility[]): string[] => list.map(f => f.facility_id)

describe('constants and limit steps', () => {
  it('shows 3 places initially, steps 3 -> 5 -> 10, and widens 2 -> 5 -> 10 km', () => {
    expect(NEAREST_LIMIT).toBe(3)
    expect([...NEAREST_LIMIT_STEPS]).toEqual([3, 5, 10])
    expect([...RADIUS_STEPS_M]).toEqual([2000, 5000, 10000])
  })

  it('steps limit 3 -> 5 -> 10 -> null (exit to all within 10 km)', () => {
    expect(nextNearestLimit(3)).toBe(5)
    expect(nextNearestLimit(5)).toBe(10)
    expect(nextNearestLimit(10)).toBeNull()
  })
})

describe('selectNearest', () => {
  it('stays at 2 km when 3 or more are inside it, and shows only the 3 nearest', () => {
    const results = [facility('d', 1900), facility('a', 100), facility('b', 500), facility('c', 1000), facility('far', 8000)]
    const { shown, radiusM } = selectNearest(results, 'all')
    expect(radiusM).toBe(2000)
    expect(ids(shown)).toEqual(['a', 'b', 'c'])
  })

  it('widens to 5 km when only one is inside 2 km', () => {
    const results = [facility('a', 800), facility('b', 3000), facility('c', 4000), facility('d', 4900), facility('e', 9000)]
    const { shown, radiusM } = selectNearest(results, 'all')
    expect(radiusM).toBe(5000)
    expect(ids(shown)).toEqual(['a', 'b', 'c'])
  })

  it('widens to 10 km when 3 are only found there', () => {
    const results = [facility('a', 800), facility('b', 6000), facility('c', 9500)]
    const { shown, radiusM } = selectNearest(results, 'all')
    expect(radiusM).toBe(10000)
    expect(ids(shown)).toEqual(['a', 'b', 'c'])
  })

  it('returns what exists at 10 km when fewer than 3 are inside it', () => {
    const { shown, radiusM } = selectNearest([facility('a', 800), facility('b', 6000)], 'all')
    expect(radiusM).toBe(10000)
    expect(ids(shown)).toEqual(['a', 'b'])
  })

  it('widens the radius to find up to 5 or 10 when limit is raised', () => {
    const results = [
      facility('a', 500), facility('b', 1000), facility('c', 1500),
      facility('d', 3000), facility('e', 4500),
      facility('f', 7000),
    ]
    const step5 = selectNearest(results, 'all', 5)
    expect(step5.radiusM).toBe(5000)
    expect(ids(step5.shown)).toEqual(['a', 'b', 'c', 'd', 'e'])

    const step10 = selectNearest(results, 'all', 10)
    expect(step10.radiusM).toBe(10000)
    expect(ids(step10.shown)).toEqual(['a', 'b', 'c', 'd', 'e', 'f'])
  })

  it('ignores anything beyond the last step', () => {
    const { shown } = selectNearest([facility('a', 800), facility('far', 12000)], 'all')
    expect(ids(shown)).toEqual(['a'])
  })

  it('returns none at 10 km when nothing is inside it', () => {
    expect(selectNearest([facility('far', 20000)], 'all')).toEqual({ shown: [], radiusM: 10000 })
  })

  it('returns no radius for an empty list', () => {
    expect(selectNearest([], 'all')).toEqual({ shown: [], radiusM: null })
  })

  it('sorts unsorted input by distance', () => {
    const { shown } = selectNearest([facility('c', 300), facility('a', 100), facility('b', 200)], 'all')
    expect(ids(shown)).toEqual(['a', 'b', 'c'])
  })

  it('applies the category filter before counting, so it can widen the radius', () => {
    const results = [
      facility('h1', 900, 'hospital'),
      facility('w1', 100), facility('w2', 200), facility('w3', 300),
      facility('h2', 4000, 'hospital'),
      facility('h3', 4500, 'hospital'),
    ]
    const { shown, radiusM } = selectNearest(results, 'hospital')
    expect(radiusM).toBe(5000)
    expect(ids(shown)).toEqual(['h1', 'h2', 'h3'])
  })

  it('orders equal distances by facility id', () => {
    const { shown } = selectNearest([facility('b', 500), facility('a', 500), facility('c', 500)], 'all')
    expect(ids(shown)).toEqual(['a', 'b', 'c'])
  })

  it('does not change the input array', () => {
    const results = [facility('b', 200), facility('a', 100)]
    selectNearest(results, 'all')
    expect(ids(results)).toEqual(['b', 'a'])
  })
})

describe('countByCategory', () => {
  it('counts the nearby set per type and in total', () => {
    const results = [
      facility('1', 1, 'hospital'), facility('2', 2, 'hospital'),
      facility('3', 3, 'ambulatory'),
      facility('4', 4, 'residential'), facility('5', 5, 'residential'), facility('6', 6, 'residential'),
    ]
    expect(countByCategory(results)).toEqual({ all: 6, hospital: 2, ambulatory: 1, residential: 3 })
  })

  it('returns zeros for an empty list', () => {
    expect(countByCategory([])).toEqual({ all: 0, hospital: 0, ambulatory: 0, residential: 0 })
  })
})

describe('readPinLabel', () => {
  it('returns the trimmed label', () => {
    expect(readPinLabel({ label: ' Danforth Ave, Toronto ' })).toBe('Danforth Ave, Toronto')
  })

  it.each([
    ['null', null],
    ['undefined', undefined],
    ['a string', 'Danforth'],
    ['an empty object', {}],
    ['an empty label', { label: '' }],
    ['a blank label', { label: '   ' }],
    ['a numeric label', { label: 5 }],
  ])('returns null for %s', (_name, state) => {
    expect(readPinLabel(state)).toBeNull()
  })

  it('cuts an over-long label to 120 characters', () => {
    const label = readPinLabel({ label: 'x'.repeat(200) })
    expect(label).toHaveLength(120)
  })
})
