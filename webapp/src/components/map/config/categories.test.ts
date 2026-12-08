import { describe, expect, it } from 'vitest'
import { CATEGORY_STYLES, FILTER_OPTIONS, LEGEND_ITEMS } from './categories'

// The data has no walk-in clinic type, so no label may promise one.
describe('category labels', () => {
  it('name the ambulatory category "Community care" everywhere', () => {
    expect(CATEGORY_STYLES.ambulatory.label).toBe('Community care')
    expect(LEGEND_ITEMS.find(item => 'letter' in item && item.letter === 'A')?.label).toBe('Community care')
    expect(FILTER_OPTIONS.find(option => option.value === 'ambulatory')?.label).toBe('Community care')
  })

  it('never mention walk-in or clinic', () => {
    const labels = [...Object.values(CATEGORY_STYLES).map(s => s.label), ...LEGEND_ITEMS.map(i => i.label), ...FILTER_OPTIONS.map(o => o.label)]
    for (const label of labels) expect(label).not.toMatch(/walk|clinic/i)
  })
})
