// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { useGeocode } from './useGeocode'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null
let api: ReturnType<typeof useGeocode> | null = null

function Probe(): null {
  api = useGeocode()
  return null
}

function mount(): void {
  host = document.createElement('div')
  root = createRoot(host)
  act(() => root!.render(<Probe />))
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  host = null
  api = null
  vi.unstubAllGlobals()
})

describe('useGeocode', () => {
  it('sends one request on a double submit', async () => {
    let resolve: (value: Response) => void = () => {}
    const fetchMock = vi.fn().mockReturnValue(new Promise<Response>(r => { resolve = r }))
    vi.stubGlobal('fetch', fetchMock)
    mount()
    let second: unknown = 'unset'
    await act(async () => {
      void api!.submit('100 Queen St W')
      second = await api!.submit('100 Queen St W')
    })
    expect(second).toBeNull()
    expect(fetchMock).toHaveBeenCalledTimes(1)
    expect(api!.status).toBe('loading')
    await act(async () => {
      resolve(new Response(JSON.stringify({ lat: 1, lng: 2, label: 'x' }), { status: 200 }))
    })
    expect(api!.status).toBe('idle')
  })

  it('exposes the error and returns null on a failure', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 'not_found' }), { status: 404 })))
    mount()
    let value: unknown = 'unset'
    await act(async () => { value = await api!.submit('nowhere') })
    expect(value).toBeNull()
    expect(api!.status).toBe('error')
    expect(api!.error?.code).toBe('not_found')
  })
})
