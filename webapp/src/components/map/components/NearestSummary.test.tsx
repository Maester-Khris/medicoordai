// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { NearestSummary } from './NearestSummary'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null

function mount(props: {
  shownCount: number
  radiusM: number | null
  categoryLabel?: string
  nextLimit?: number | null
  limitReached?: boolean
  onShowMore?: () => void
}): HTMLDivElement {
  host = document.createElement('div')
  document.body.appendChild(host)
  root = createRoot(host)
  act(() => root!.render(
    <NearestSummary
      shownCount={props.shownCount}
      radiusM={props.radiusM}
      categoryLabel={props.categoryLabel ?? 'All'}
      nextLimit={props.nextLimit !== undefined ? props.nextLimit : 5}
      limitReached={props.limitReached}
      onShowMore={props.onShowMore ?? (() => {})}
    />,
  ))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('NearestSummary', () => {
  it('says how many are shown and within what radius', () => {
    expect(mount({ shownCount: 3, radiusM: 2000 }).textContent).toContain('3 nearest within 2 km')
  })

  it('reports a smaller count at the widest radius', () => {
    expect(mount({ shownCount: 2, radiusM: 10000 }).textContent).toContain('2 nearest within 10 km')
  })

  it('names the type when none are found', () => {
    expect(mount({ shownCount: 0, radiusM: 10000, categoryLabel: 'Hospital' }).textContent)
      .toContain('No hospitals within 10 km')
  })

  it('does not say "All" when nothing is found for all types', () => {
    expect(mount({ shownCount: 0, radiusM: 10000, categoryLabel: 'All' }).textContent)
      .toContain('No places within 10 km')
  })

  it('offers one real, focusable Show more nearby (5) button when nextLimit is 5', () => {
    const buttons = mount({ shownCount: 3, radiusM: 2000, nextLimit: 5 }).querySelectorAll('button')
    expect(buttons).toHaveLength(1)
    expect(buttons[0].textContent).toBe('Show more nearby (5)')
    expect(buttons[0].disabled).toBe(false)
    expect(buttons[0].tabIndex).toBeGreaterThanOrEqual(0)
  })

  it('labels the button Show more nearby (10) when nextLimit is 10, and Show all within 10 km when nextLimit is null', () => {
    const el10 = mount({ shownCount: 5, radiusM: 5000, nextLimit: 10 })
    expect(el10.querySelector('button')!.textContent).toBe('Show more nearby (10)')
    act(() => root?.unmount())
    host?.remove()
    const elAll = mount({ shownCount: 10, radiusM: 10000, nextLimit: null })
    expect(elAll.querySelector('button')!.textContent).toBe('Show all within 10 km')
  })

  it('calls onShowMore once when the button is clicked', () => {
    const onShowMore = vi.fn()
    const el = mount({ shownCount: 3, radiusM: 2000, onShowMore })
    act(() => el.querySelector('button')!.click())
    expect(onShowMore).toHaveBeenCalledTimes(1)
  })

  it('names the chosen type, singular for one place', () => {
    expect(mount({ shownCount: 3, radiusM: 2000, categoryLabel: 'Hospital' }).textContent)
      .toContain('3 nearest hospitals within 2 km')
    act(() => root?.unmount()); host?.remove()
    expect(mount({ shownCount: 1, radiusM: 10000, categoryLabel: 'Community care' }).textContent)
      .toContain('1 nearest community care place within 10 km')
    act(() => root?.unmount()); host?.remove()
    expect(mount({ shownCount: 5, radiusM: 5000, categoryLabel: 'Residential' }).textContent)
      .toContain('5 nearest residential care places within 5 km')
  })

  it('does not claim none exist when the result limit was reached', () => {
    const el = mount({ shownCount: 0, radiusM: 10000, limitReached: true })
    expect(el.textContent).toContain('No matching places among the 50 nearest')
    expect(el.textContent).not.toContain('within 10 km No')
    expect(el.textContent).not.toContain('No places')
  })

  it('does not promise all places on the last step when the result limit was reached', () => {
    const el = mount({ shownCount: 10, radiusM: 10000, nextLimit: null, limitReached: true })
    expect(el.querySelector('button')!.textContent).toBe('Show 50 nearest within 10 km')
  })
})
