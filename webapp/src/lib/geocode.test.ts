import { afterEach, describe, expect, it, vi } from 'vitest'
import { GeocodeApiError, postGeocode } from './geocode'

const RESULT = { lat: 43.6525, lng: -79.3841, label: '100 Queen St W, Toronto, ON' }

function stubFetch(status: number, body: unknown): ReturnType<typeof vi.fn> {
  const fn = vi.fn().mockResolvedValue(new Response(JSON.stringify(body), { status }))
  vi.stubGlobal('fetch', fn)
  return fn
}

async function failure(): Promise<GeocodeApiError> {
  try {
    await postGeocode('x')
  } catch (error) {
    return error as GeocodeApiError
  }
  throw new Error('expected postGeocode to throw')
}

afterEach(() => vi.unstubAllGlobals())

describe('postGeocode', () => {
  it('posts the text as JSON and returns the result', async () => {
    const fetchMock = stubFetch(200, RESULT)
    await expect(postGeocode('100 Queen St W')).resolves.toEqual(RESULT)
    const [url, init] = fetchMock.mock.calls[0] as [string, RequestInit]
    expect(url.endsWith('/geocode')).toBe(true)
    expect(init.method).toBe('POST')
    expect(JSON.parse(init.body as string)).toEqual({ text: '100 Queen St W' })
  })

  it.each([
    [404, { code: 'not_found' }, 'not_found'],
    [404, { code: 'disabled' }, 'disabled'],
    [429, { code: 'daily_cap' }, 'daily_cap'],
    [503, { code: 'unavailable' }, 'unavailable'],
    [422, { code: 'invalid' }, 'not_found'],
    [500, {}, 'unavailable'],
  ])('maps %i %j to %s', async (status, body, code) => {
    stubFetch(status, body)
    const error = await failure()
    expect(error).toBeInstanceOf(GeocodeApiError)
    expect(error.code).toBe(code)
  })

  it('carries retry_after on busy', async () => {
    stubFetch(429, { code: 'busy', retry_after: 37 })
    const error = await failure()
    expect(error.code).toBe('busy')
    expect(error.retryAfter).toBe(37)
  })

  it('maps a rejected fetch to network', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))
    expect((await failure()).code).toBe('network')
  })
})
