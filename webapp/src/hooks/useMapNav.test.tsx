// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { Facility, MapNavMode, MapNavPlan, MapNavResponse, MapViewState } from '@shared/types'
import type { MapPlanOrigins } from '../lib/mapNavRun'
import { useMapNav } from './useMapNav'

const apiFetchMock = vi.fn()
vi.mock('../lib/apiClient', () => ({ apiFetch: (...args: unknown[]) => apiFetchMock(...args) }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const USER = { lat: 43.6532, lng: -79.3832 }
const ORIGINS: MapPlanOrigins = { user: USER, anchor: null, downtown: USER }

function baseView(): MapViewState {
  return {
    categoryFilter: 'all', openNow: false, open24h: false, openWeekends: false, waitTime: 'all',
    radius_km: null, highlightedIds: [], nearestMode: false, nearestLimit: 3, manualPin: null,
    selectedFacilityId: null, center: null, zoom: null,
  }
}

function facility(id: string, lat: number, lng: number): Facility {
  return {
    id, name: `Facility ${id}`, category: 'hospital', source_facility_type: 'general',
    accepted_severity: ['routine', 'moderate', 'urgent', 'emergent'], address: 'Toronto, ON', lat, lng,
  }
}
// f-near is about 3 km from USER and f-far about 5 km: both fall outside a 1 km search and inside 10 km.
const FACILITIES: Facility[] = [facility('f-near', 43.68, -79.3832), facility('f-far', 43.70, -79.3832)]

const CATEGORY_HOSPITAL: MapNavPlan = { steps: [{ action: 'set_category', category: 'hospital' }] }
const EXTRA_FIELD_PLAN = { steps: [{ action: 'set_category', category: 'hospital', lat: 1 }] }
const NO_MATCH_PLAN: MapNavPlan = {
  steps: [{ action: 'search_facilities', category: 'hospital', open_now: false, origin: 'user', radius_km: 1, sort: 'distance', limit: 3 }],
}

function planResponse(plan: unknown): Response {
  const body: MapNavResponse = { outcome: 'plan', plan: plan as MapNavPlan, nearby_hospitals: [] }
  return new Response(JSON.stringify(body), { status: 200 })
}

// One pending apiFetch call that the test settles by hand; it rejects with AbortError when its signal aborts.
interface Pending { resolve: (r: Response) => void; reject: (e: unknown) => void; signal: AbortSignal | undefined }
function queueFetch(): Pending[] {
  const pending: Pending[] = []
  apiFetchMock.mockImplementation((_path: string, init?: RequestInit) =>
    new Promise<Response>((resolve, reject) => {
      const signal = init?.signal ?? undefined
      signal?.addEventListener('abort', () => reject(new DOMException('aborted', 'AbortError')))
      pending.push({ resolve, reject, signal })
    }),
  )
  return pending
}

interface HarnessProps { sessionId: string; mode: MapNavMode; restoreUndo?: boolean; origins?: MapPlanOrigins }
let root: Root | null = null
let nav: ReturnType<typeof useMapNav>
let currentView: MapViewState
let externalSetView: (v: MapViewState) => void
const setViewSpy = vi.fn()

function Harness({ sessionId, mode, restoreUndo, origins }: HarnessProps): null {
  const [view, setViewState] = useState<MapViewState>(baseView)
  currentView = view
  externalSetView = setViewState
  nav = useMapNav({
    facilities: FACILITIES,
    view,
    setView: (v) => { setViewSpy(v); setViewState(v) },
    origins: origins ?? ORIGINS,
    sessionId,
    mode,
    restoreUndo,
  })
  return null
}

function mount(props: HarnessProps = { sessionId: 's1', mode: 'enforce' }): void {
  root = createRoot(document.createElement('div'))
  act(() => root!.render(<Harness {...props} />))
}
function rerender(props: HarnessProps): void {
  act(() => root!.render(<Harness {...props} />))
}
async function submitAndSettle(query = 'show hospitals'): Promise<void> {
  await act(async () => { nav.submit(query, null) })
}

beforeEach(() => { apiFetchMock.mockReset(); setViewSpy.mockReset() })
afterEach(() => {
  act(() => root?.unmount())
  root = null
  vi.useRealTimers()
})

describe('useMapNav', () => {
  it('request_tells_the_server_whether_gps_exists', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    const body = JSON.parse((apiFetchMock.mock.calls[0][1] as { body: string }).body)
    expect(body.has_user_coords).toBe(true) // ORIGINS.user is set in this harness
  })

  it('the_applied_chip_for_the_ambulatory_category_says_community_care', async () => {
    apiFetchMock.mockResolvedValue(planResponse({ steps: [{ action: 'set_category', category: 'ambulatory' }] }))
    mount()
    await submitAndSettle()
    expect(nav.appliedChips).toEqual(['Community care'])
  })

  it('valid_plan_applies_once_and_snapshots_before_apply', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    expect(setViewSpy).toHaveBeenCalledTimes(1)
    expect(currentView.categoryFilter).toBe('hospital')
    expect(nav.status).toBe('applied')
    expect(nav.canUndo).toBe(true)
    expect(nav.appliedChips).toHaveLength(1)
    expect(nav.answer).not.toBeNull()
    act(() => nav.undo())
    expect(currentView).toEqual(baseView()) // the snapshot was taken before the apply
  })

  it('undo_clears_the_answer_of_the_plan_it_reverted', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    expect(nav.answer).not.toBeNull()
    act(() => nav.undo())
    expect(nav.answer).toBeNull()
    expect(nav.appliedChips).toHaveLength(0)
  })

  it('manual_filter_edit_clears_the_answer_of_the_discarded_plan', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    expect(nav.answer).not.toBeNull()
    act(() => externalSetView({ ...currentView, openNow: true }))
    expect(nav.answer).toBeNull()
  })

  it('undo_restores_whole_snapshot_in_one_step', async () => {
    apiFetchMock.mockResolvedValue(planResponse({
      steps: [
        { action: 'set_category', category: 'hospital' },
        { action: 'set_hours', filter: 'open_now', enabled: true },
        { action: 'set_proximity', radius_km: 5 },
      ],
    }))
    mount()
    await submitAndSettle()
    expect(setViewSpy).toHaveBeenCalledTimes(1) // three steps, one commit
    act(() => nav.undo())
    expect(setViewSpy).toHaveBeenCalledTimes(2) // one undo reverts the whole plan
    expect(currentView).toEqual(baseView())
    expect(nav.canUndo).toBe(false)
  })

  it('second_request_aborts_first_and_drops_stale_response', async () => {
    const pending = queueFetch()
    mount()
    act(() => nav.submit('first', null))
    act(() => nav.submit('second', null))
    expect(pending).toHaveLength(2)
    expect(pending[0].signal?.aborted).toBe(true)
    await act(async () => { pending[1].resolve(planResponse(CATEGORY_HOSPITAL)) })
    await act(async () => {
      pending[0].resolve(planResponse({ steps: [{ action: 'set_category', category: 'ambulatory' }] }))
    })
    expect(setViewSpy).toHaveBeenCalledTimes(1)
    expect(currentView.categoryFilter).toBe('hospital')
  })

  it('rejected_or_aborted_request_keeps_previous_undo', async () => {
    apiFetchMock.mockResolvedValueOnce(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    expect(nav.canUndo).toBe(true)

    apiFetchMock.mockResolvedValueOnce(planResponse(EXTRA_FIELD_PLAN)) // fails the validator
    await submitAndSettle('bad plan')
    expect(nav.status).toBe('rejected')
    expect(setViewSpy).toHaveBeenCalledTimes(1)
    expect(nav.canUndo).toBe(true)

    const pending = queueFetch()
    act(() => nav.submit('aborted one', null))
    act(() => nav.submit('latest', null))
    expect(pending[0].signal?.aborted).toBe(true)
    expect(nav.canUndo).toBe(true)

    act(() => nav.undo())
    expect(currentView).toEqual(baseView())
  })

  it('manual_filter_edit_clears_undo', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount()
    await submitAndSettle()
    expect(nav.canUndo).toBe(true)
    act(() => externalSetView({ ...currentView, openNow: true }))
    expect(nav.canUndo).toBe(false)
  })

  it('undo_is_kept_per_chat_when_restore_is_on', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount({ sessionId: 's1', mode: 'enforce', restoreUndo: true })
    await submitAndSettle()
    const applied = currentView
    act(() => { externalSetView(baseView()); root!.render(<Harness sessionId="s2" mode="enforce" restoreUndo />) })
    expect(nav.canUndo).toBe(false) // chat s2 has nothing to undo
    act(() => { externalSetView(applied); root!.render(<Harness sessionId="s1" mode="enforce" restoreUndo />) })
    expect(nav.canUndo).toBe(true)
    expect(nav.appliedChips).toHaveLength(1)
    act(() => nav.undo())
    expect(currentView).toEqual(baseView())
  })

  it('undo_is_not_kept_across_chats_when_restore_is_off', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount({ sessionId: 's1', mode: 'enforce' })
    await submitAndSettle()
    const applied = currentView
    act(() => { externalSetView(baseView()); root!.render(<Harness sessionId="s2" mode="enforce" />) })
    act(() => { externalSetView(applied); root!.render(<Harness sessionId="s1" mode="enforce" />) })
    expect(nav.canUndo).toBe(false)
  })

  it('chat_switch_drops_pending_response', async () => {
    const pending = queueFetch()
    mount({ sessionId: 's1', mode: 'enforce' })
    act(() => nav.submit('show hospitals', null))
    rerender({ sessionId: 's2', mode: 'enforce' })
    expect(pending[0].signal?.aborted).toBe(true)
    await act(async () => { pending[0].resolve(planResponse(CATEGORY_HOSPITAL)) })
    expect(setViewSpy).not.toHaveBeenCalled()
    expect(nav.status).toBe('idle')
    expect(nav.canUndo).toBe(false)
  })

  describe('backend_down_5xx_429_timeout_each_give_unavailable_with_chat_offer', () => {
    it.each([
      ['500', () => apiFetchMock.mockResolvedValue(new Response('{}', { status: 500 }))],
      ['429', () => apiFetchMock.mockResolvedValue(new Response(JSON.stringify({ code: 'busy', retry_after: 30 }), { status: 429 }))],
      ['network error', () => apiFetchMock.mockRejectedValue(new TypeError('failed to fetch'))],
    ])('%s', async (_name, arrange) => {
      arrange()
      mount()
      await submitAndSettle()
      expect(nav.status).toBe('unavailable')
      expect(nav.answer).not.toBeNull()
      expect(setViewSpy).not.toHaveBeenCalled()
    })

    it('timeout after 8 seconds', async () => {
      vi.useFakeTimers()
      queueFetch()
      mount()
      act(() => nav.submit('show hospitals', null))
      await act(async () => { await vi.advanceTimersByTimeAsync(8001) })
      expect(nav.status).toBe('unavailable')
      expect(setViewSpy).not.toHaveBeenCalled()
    })
  })

  it('red_flag_shows_hospitals_and_does_not_apply_a_plan', async () => {
    const hospital = { id: 'f-near', name: 'Facility f-near', category: 'hospital', address: 'Toronto, ON', lat: 43.68, lng: -79.3832, distanceKm: 3.0 }
    const body: MapNavResponse = { outcome: 'red_flag', plan: null, nearby_hospitals: [hospital] as MapNavResponse['nearby_hospitals'] }
    apiFetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status: 200 }))
    mount()
    await submitAndSettle('crushing chest pain')
    expect(nav.status).toBe('red_flag')
    expect(nav.hospitals).toHaveLength(1)
    expect(setViewSpy).not.toHaveBeenCalled()
  })

  it('shadow_mode_never_changes_view', async () => {
    apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
    mount({ sessionId: 's1', mode: 'shadow' })
    await submitAndSettle()
    expect(setViewSpy).not.toHaveBeenCalled()
    expect(nav.canUndo).toBe(false)
  })

  it('anchor_sent_with_a_request_is_the_plan_origin_and_goes_in_the_body_only', async () => {
    const anchorPlan: MapNavPlan = {
      steps: [{ action: 'search_facilities', category: 'hospital', open_now: false, origin: 'anchor', radius_km: 10, sort: 'distance', limit: 3 }],
    }
    apiFetchMock.mockResolvedValue(planResponse(anchorPlan))
    mount() // origins.anchor is null: only the anchor sent with the request can make this plan valid
    await act(async () => { nav.submit('hospitals near there', { lat: 43.7, lng: -79.4 }) })
    expect(nav.status).toBe('applied')
    const [path, init] = apiFetchMock.mock.calls[0] as [string, RequestInit]
    expect(path).toBe('/map/plan') // no coordinates or text in the URL
    expect(JSON.parse(String(init.body))).toEqual({ query: 'hospitals near there', anchor: { lat: 43.7, lng: -79.4 }, has_user_coords: true })
  })

  const GENERIC_EMPTY = "The map doesn't have that kind of place yet. Try hospitals, community care or residential care."
  const NO_WALK_IN = "The map has no walk-in or clinic information. Nearest real options: community health centres, family health teams, and the nurse practitioner led clinic."

  it.each([
    ['unsupported_place', GENERIC_EMPTY],
    [undefined, GENERIC_EMPTY],
    ['kind_not_in_data', NO_WALK_IN],
  ] as const)('empty_answer_for_reason_%s_is_honest_about_what_the_map_has', async (reason, expected) => {
    const body: MapNavResponse = { outcome: 'empty', plan: null, nearby_hospitals: [], ...(reason ? { reason } : {}) }
    apiFetchMock.mockResolvedValue(new Response(JSON.stringify(body), { status: 200 }))
    mount()
    await submitAndSettle('nearest pharmacy')
    expect(nav.status).toBe('empty')
    expect(nav.answer).toBe(expected)
  })

  it('a null reason (the server always sends the key) reads as no reason', async () => {
    apiFetchMock.mockResolvedValue(new Response(JSON.stringify({ outcome: 'empty', plan: null, nearby_hospitals: [], reason: null }), { status: 200 }))
    mount()
    await submitAndSettle('show me something nice')
    expect(nav.answer).toBe(GENERIC_EMPTY)
  })

  it('unavailable_keeps_its_own_notice_so_a_provider_failure_is_not_shown_as_a_data_gap', async () => {
    apiFetchMock.mockResolvedValue(new Response(JSON.stringify({ outcome: 'unavailable', plan: null, nearby_hospitals: [] } satisfies MapNavResponse), { status: 200 }))
    mount()
    await submitAndSettle('nearest hospital')
    expect(nav.status).toBe('unavailable')
    expect(nav.answer).toBe("Couldn't update the map from that.")
  })

  describe('downtown_fallback', () => {
    const NO_GPS: MapPlanOrigins = { user: null, anchor: null, downtown: USER }
    const ANCHOR_SEARCH: MapNavPlan = {
      steps: [{ action: 'search_facilities', category: 'hospital', open_now: false, origin: 'anchor', radius_km: 10, sort: 'distance', limit: 3 }],
    }
    const bodyOf = (): { anchor: unknown; has_user_coords: boolean } =>
      JSON.parse((apiFetchMock.mock.calls[0][1] as { body: string }).body)

    it('without_gps_or_anchor_the_request_carries_downtown_as_the_anchor', async () => {
      apiFetchMock.mockResolvedValue(planResponse(ANCHOR_SEARCH))
      mount({ sessionId: 's1', mode: 'enforce', origins: NO_GPS })
      await submitAndSettle('hospitals within 10 km')
      expect(bodyOf()).toMatchObject({ anchor: USER, has_user_coords: false })
    })

    it('the_answer_says_near_downtown_toronto_not_pinned_location', async () => {
      apiFetchMock.mockResolvedValue(planResponse(ANCHOR_SEARCH))
      mount({ sessionId: 's1', mode: 'enforce', origins: NO_GPS })
      await submitAndSettle('hospitals within 10 km')
      expect(nav.status).toBe('applied')
      expect(nav.answer).toContain('near downtown Toronto')
      expect(nav.answer).not.toContain('pinned location')
    })

    it('gps_present_means_no_fallback_anchor', async () => {
      apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
      mount()
      await submitAndSettle()
      expect(bodyOf()).toMatchObject({ anchor: null, has_user_coords: true })
    })

    it('a_typed_anchor_beats_the_fallback_and_keeps_its_own_label', async () => {
      apiFetchMock.mockResolvedValue(planResponse(ANCHOR_SEARCH))
      mount({ sessionId: 's1', mode: 'enforce', origins: NO_GPS })
      await act(async () => { nav.submit('hospitals within 10 km', { lat: 43.7, lng: -79.4 }) })
      expect(bodyOf().anchor).toEqual({ lat: 43.7, lng: -79.4 })
      expect(nav.answer).toContain('pinned location')
    })

    it('the_fallback_is_not_sticky_once_gps_arrives', async () => {
      apiFetchMock.mockResolvedValue(planResponse(CATEGORY_HOSPITAL))
      mount({ sessionId: 's1', mode: 'enforce', origins: NO_GPS })
      rerender({ sessionId: 's1', mode: 'enforce' })
      await submitAndSettle()
      expect(bodyOf()).toMatchObject({ anchor: null, has_user_coords: true })
    })
  })

  it('mode_off_makes_no_request', async () => {
    mount({ sessionId: 's1', mode: 'off' })
    await submitAndSettle()
    expect(apiFetchMock).not.toHaveBeenCalled()
    expect(nav.status).toBe('idle')
  })

  it('tapped_alternative_revalidates_and_gets_its_own_undo', async () => {
    apiFetchMock.mockResolvedValue(planResponse(NO_MATCH_PLAN))
    mount()
    await submitAndSettle('hospitals within 1 km')
    expect(nav.status).toBe('no_match')
    expect(setViewSpy).not.toHaveBeenCalled() // an empty result never moves the map
    expect(nav.alternatives.length).toBeGreaterThan(0)
    expect(nav.canUndo).toBe(false)

    act(() => nav.runAlternative(nav.alternatives[0]))
    expect(setViewSpy).toHaveBeenCalledTimes(1)
    expect(nav.canUndo).toBe(true)
    act(() => nav.undo())
    expect(currentView).toEqual(baseView())
  })

  it('removeChip_reruns_the_plan_without_that_step_and_the_last_chip_undoes', async () => {
    apiFetchMock.mockResolvedValue(planResponse({
      steps: [
        { action: 'set_category', category: 'hospital' },
        { action: 'set_hours', filter: 'open_now', enabled: true },
      ],
    }))
    mount()
    await submitAndSettle()
    expect(nav.appliedChips).toHaveLength(2)
    act(() => nav.removeChip(0))
    expect(currentView.categoryFilter).toBe('all')
    expect(currentView.openNow).toBe(true)
    expect(nav.appliedChips).toHaveLength(1)
    act(() => nav.removeChip(0))
    expect(currentView).toEqual(baseView())
    expect(nav.canUndo).toBe(false)
  })
})
