import { describe, expect, it } from 'vitest'
import { groupByLocation } from './groupByLocation'

const at = (id: string, lat: number, lng: number) => ({ id, lat, lng })

describe('groupByLocation', () => {
  it('puts places with identical coordinates together, keeping the given order', () => {
    const groups = groupByLocation([at('a', 1, 2), at('b', 3, 4), at('c', 1, 2)])
    expect(groups.map(g => g.map(p => p.id))).toEqual([['a', 'c'], ['b']])
  })

  it('keeps nearly identical coordinates apart', () => {
    expect(groupByLocation([at('a', 1, 2), at('b', 1, 2.00000001)])).toHaveLength(2)
  })
})
