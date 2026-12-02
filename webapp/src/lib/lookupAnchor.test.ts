import { describe, it, expect, afterEach, vi } from 'vitest'
import { PROXIMITY_OPTIONS } from '../components/map/config/proximity'
import { LOOKUP_PROXIMITY, parseLookupAnchor, lookupUrl, readLookupAnchor } from './lookupAnchor'

describe('parseLookupAnchor', () => {
  it('reads a valid pair', () => {
    expect(parseLookupAnchor('?lat=43.6532&lng=-79.3832')).toEqual({ lat: 43.6532, lng: -79.3832 })
  })

  it.each([
    '', '?lat=abc&lng=1', '?lat=43.6', '?lng=-79.3', '?lat=91&lng=0', '?lat=0&lng=181',
    '?lat=NaN&lng=1', '?lat=1&lng=Infinity', '?lat=&lng=',
  ])('ignores %s', (search) => {
    expect(parseLookupAnchor(search)).toBeNull()
  })
})

describe('lookupUrl', () => {
  it('rounds to 4 decimals and carries no text', () => {
    expect(lookupUrl(43.653212, -79.38321)).toBe('/app?lat=43.6532&lng=-79.3832')
  })
})

describe('readLookupAnchor', () => {
  afterEach(() => vi.unstubAllGlobals())

  it('is null without a window (prerender build)', () => {
    vi.stubGlobal('window', undefined)
    expect(readLookupAnchor()).toBeNull()
  })

  it('reads window.location.search', () => {
    vi.stubGlobal('window', { location: { search: '?lat=43.7&lng=-79.4' } })
    expect(readLookupAnchor()).toEqual({ lat: 43.7, lng: -79.4 })
  })
})

describe('LOOKUP_PROXIMITY', () => {
  it('is a radius the map can apply', () => {
    expect(PROXIMITY_OPTIONS.map(o => o.value)).toContain(LOOKUP_PROXIMITY)
  })
})
