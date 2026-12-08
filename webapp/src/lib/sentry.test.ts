// @vitest-environment jsdom
import { afterAll, beforeAll, describe, expect, it } from 'vitest'
import * as Sentry from '@sentry/react'
import { sentryOptions } from './sentry'

const sent: string[] = []

describe('what the browser sends to Sentry', () => {
  beforeAll(() => {
    // a lookup arrival: the visitor's position is in the page address
    window.history.replaceState({}, '', '/app?lat=43.6532&lng=-79.3832')
    Sentry.init({
      ...sentryOptions('http://public@localhost:1/1'),
      tracesSampleRate: 1,
      // keeps envelopes in memory: nothing is sent
      transport: () => ({
        send: envelope => { sent.push(JSON.stringify(envelope)); return Promise.resolve({}) },
        flush: () => Promise.resolve(true),
      }),
    })
  })

  afterAll(async () => { await Sentry.close() })

  it('removes coordinates from errors, breadcrumbs and spans, and keeps the rest', async () => {
    Sentry.addBreadcrumb({ category: 'navigation', data: { from: '/', to: '/app?lat=43.1111&lng=-79.1111' } })
    Sentry.addBreadcrumb({
      category: 'fetch',
      data: { method: 'GET', url: 'http://api.test/facilities/nearby?lat=43.2222&lng=-79.2222&radius_m=2000' },
    })
    Sentry.startSpan(
      {
        name: 'GET /facilities/nearby?lat=43.3333&lng=-79.3333',
        op: 'http.client',
        forceTransaction: true,
        attributes: { 'http.query': '?lat=43.4444&lng=-79.4444', url: 'http://api.test/x?a=1&LNG=-79.5555' },
      },
      () => { Sentry.startSpan({ name: 'child /app?lat=43.6666&lng=-79.6666' }, () => undefined) },
    )
    Sentry.captureException(new Error('boom'))
    await Sentry.flush(2000)

    const all = sent.join('\n')
    expect(all).toContain('boom')
    expect(all).toContain('radius_m=2000')
    expect(all).toContain('"type":"transaction"')
    expect(all).toContain('lat=[removed]')
    // check each planted coordinate: a pattern like (43|79)\.\d{4} also matches float timestamps
    for (const coord of ['6532', '3832', '1111', '2222', '3333', '4444', '5555', '6666']) {
      expect(all).not.toMatch(new RegExp(`(43|79)\\.${coord}`))
    }
  })

  it('does not record sessions for replay: the recording keeps the full page address', () => {
    const options = sentryOptions('http://public@localhost:1/1')
    expect(JSON.stringify((options.integrations as { name: string }[]).map(i => i.name))).not.toContain('Replay')
    expect(options.replaysOnErrorSampleRate).toBeUndefined()
    expect(options.replaysSessionSampleRate).toBeUndefined()
  })
})
