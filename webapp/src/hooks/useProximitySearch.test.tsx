// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { NearbyFacility, UserAnchor } from '../../../shared/types'
import { useProximitySearch } from './useProximitySearch'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let api: ReturnType<typeof useProximitySearch> | null = null

const A: UserAnchor = { lat: 43.65, lng: -79.38, source: 'manual' }
const B: UserAnchor = { lat: 43.7, lng: -79.4, source: 'manual' }
const near = (id: string): NearbyFacility => ({ facility_id: id, distance_m: 100, category: 'hospital' } as NearbyFacility)

const seen: Array<{ n: number; loading: boolean }> = []

function Probe({ anchor }: { anchor: UserAnchor }): null {
  api = useProximitySearch(anchor, '10 km', 'all')
  seen.push({ n: api.results.length, loading: api.loading })
  return null
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  api = null
  vi.unstubAllGlobals()
})

describe('useProximitySearch', () => {
  it('never returns the previous anchor results for a new anchor', async () => {
    let resolveB: (value: Response) => void = () => {}
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(JSON.stringify([near('old')]), { status: 200 }))
      .mockReturnValueOnce(new Promise<Response>(r => { resolveB = r }))
    vi.stubGlobal('fetch', fetchMock)
    const host = document.createElement('div')
    root = createRoot(host)
    await act(async () => root!.render(<Probe anchor={A} />))
    expect(api!.results.map(r => r.facility_id)).toEqual(['old'])

    // The render right after the anchor change must already be empty and loading.
    seen.length = 0
    await act(async () => root!.render(<Probe anchor={B} />))
    expect(seen[0]).toEqual({ n: 0, loading: true })

    await act(async () => resolveB(new Response(JSON.stringify([near('new')]), { status: 200 })))
    expect(seen[seen.length - 1]).toEqual({ n: 1, loading: false })
  })

  it('sends the point in a POST body and never in the URL', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('[]', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    const host = document.createElement('div')
    root = createRoot(host)
    await act(async () => root!.render(<Probe anchor={A} />))

    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url.endsWith('/facilities/nearby')).toBe(true)
    expect(url).not.toContain('?')
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ lat: A.lat, lng: A.lng, radius_m: 10000 })
  })

  it('includes the category in the body when one is chosen', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response('[]', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    function Cat(): null { useProximitySearch(A, '10 km', 'hospital'); return null }
    const host = document.createElement('div')
    root = createRoot(host)
    await act(async () => root!.render(<Cat />))

    const init = fetchMock.mock.calls[0][1] as RequestInit
    expect(JSON.parse(init.body as string).category).toBe('hospital')
  })

  it('custom_radius_filters_client_side_and_does_not_skip_the_query', async () => {
    const at = (id: string, distance_m: number): NearbyFacility => ({ facility_id: id, distance_m, category: 'hospital' } as NearbyFacility)
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify([at('in', 3000), at('out', 8000)]), { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    function RadiusProbe({ maxKm }: { maxKm: number | null }): null {
      api = useProximitySearch(A, '10 km', 'all', maxKm)
      return null
    }
    root = createRoot(document.createElement('div'))
    await act(async () => root!.render(<RadiusProbe maxKm={5} />))
    // 5 km is not a preset: the query still runs, at the preset that covers it, and the answer is cut by distance here.
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(JSON.parse(String((fetchMock.mock.calls[0][1] as RequestInit).body)).radius_m).toBe(10000)
    expect(api!.results.map(r => r.facility_id)).toEqual(['in'])
    // Changing only the custom radius filters again without a new request.
    await act(async () => root!.render(<RadiusProbe maxKm={null} />))
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(api!.results.map(r => r.facility_id)).toEqual(['in', 'out'])
  })
})
