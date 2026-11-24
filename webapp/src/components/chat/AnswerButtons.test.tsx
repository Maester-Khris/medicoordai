// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import type { AnswerOption, AnswerQuestion } from '@shared/types'
import { AnswerButtons } from './AnswerButtons'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const DURATION: AnswerQuestion = {
  slot_type: 'duration',
  options: [
    { id: 'under_hour', label: 'Under an hour', text: 'Less than an hour.' },
    { id: 'few_hours', label: 'A few hours', text: 'A few hours.' },
    { id: 'about_day', label: 'About a day', text: 'About a day.' },
    { id: 'few_days', label: 'A few days', text: 'A few days.' },
    { id: 'week_plus', label: 'A week or more', text: 'A week or more.' },
  ],
}
const ONSET: AnswerQuestion = {
  slot_type: 'onset',
  options: [{ id: 'just_now', label: 'Just now', text: 'It just started.' }],
}
const QUESTION_TEXT = 'How long has she had the fever?'

let root: Root | null = null
let host: HTMLDivElement | null = null

interface Overrides { question?: AnswerQuestion; disabled?: boolean; chosenId?: string | null }

function render(onTap: (option: AnswerOption) => void, o: Overrides = {}): HTMLDivElement {
  if (!host) {
    host = document.createElement('div')
    document.body.appendChild(host)
    root = createRoot(host)
  }
  act(() => root!.render(
    <AnswerButtons
      question={o.question ?? DURATION}
      label={QUESTION_TEXT}
      disabled={o.disabled ?? false}
      chosenId={o.chosenId ?? null}
      onTap={onTap}
    />,
  ))
  return host
}

const buttons = (el: HTMLElement): HTMLButtonElement[] => Array.from(el.querySelectorAll('button'))

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('AnswerButtons', () => {
  it('renders one native button per option with its label', () => {
    const el = render(() => {})
    expect(buttons(el).map(b => b.textContent)).toEqual(DURATION.options.map(o => o.label))
    expect(buttons(el).every(b => b.type === 'button')).toBe(true)
  })

  it('names the group by the question text', () => {
    const group = render(() => {}).querySelector('[role="group"]')
    expect(group?.getAttribute('aria-label')).toBe(QUESTION_TEXT)
  })

  it('always shows the typed-answer hint', () => {
    expect(render(() => {}).textContent).toContain('Or type your own answer.')
  })

  it('calls onTap with the option when a button is clicked', () => {
    const onTap = vi.fn()
    const el = render(onTap)
    act(() => buttons(el)[3].click())
    expect(onTap).toHaveBeenCalledTimes(1)
    expect(onTap).toHaveBeenCalledWith(DURATION.options[3])
  })

  it('sends once when tapped twice before the parent has re-rendered', () => {
    const onTap = vi.fn()
    const el = render(onTap)
    act(() => { buttons(el)[0].click(); buttons(el)[1].click() })
    expect(onTap).toHaveBeenCalledTimes(1)
  })

  it('accepts a tap again when a new question replaces the old one', () => {
    const onTap = vi.fn()
    const el = render(onTap)
    act(() => buttons(el)[0].click())
    render(onTap, { question: ONSET })
    act(() => buttons(el)[0].click())
    expect(onTap).toHaveBeenCalledTimes(2)
    expect(onTap).toHaveBeenLastCalledWith(ONSET.options[0])
  })

  it('ignores clicks while disabled and keeps the buttons focusable (aria-disabled, not the disabled attribute)', () => {
    const onTap = vi.fn()
    const el = render(onTap, { disabled: true })
    expect(buttons(el).every(b => b.getAttribute('aria-disabled') === 'true' && !b.disabled)).toBe(true)
    act(() => buttons(el)[2].click())
    expect(onTap).not.toHaveBeenCalled()
  })

  it('marks only the chosen option as pressed', () => {
    const el = render(() => {}, { disabled: true, chosenId: 'about_day' })
    expect(buttons(el).map(b => b.getAttribute('aria-pressed'))).toEqual(['false', 'false', 'true', 'false', 'false'])
  })

  it('keeps focus on the tapped button after it is marked chosen', () => {
    const el = render(() => {})
    const tapped = buttons(el)[1]
    act(() => tapped.focus())
    render(() => {}, { disabled: true, chosenId: 'few_hours' })
    expect(document.activeElement).toBe(buttons(el)[1])
  })

  it('exposes the option id for tests and analytics hooks', () => {
    expect(buttons(render(() => {})).map(b => b.dataset.optionId)).toEqual(DURATION.options.map(o => o.id))
  })
})
