import { describe, expect, it } from 'vitest'
import { readInitialPrompt } from './initialPrompt'

describe('readInitialPrompt', () => {
  it('returns trimmed prompt string when present', () => {
    expect(readInitialPrompt({ initialPrompt: '  Twisted ankle near Union  ' })).toBe('Twisted ankle near Union')
  })

  it('returns null for blank, non-string, or missing state', () => {
    expect(readInitialPrompt(null)).toBeNull()
    expect(readInitialPrompt(undefined)).toBeNull()
    expect(readInitialPrompt({})).toBeNull()
    expect(readInitialPrompt({ initialPrompt: '   ' })).toBeNull()
    expect(readInitialPrompt({ initialPrompt: 42 })).toBeNull()
  })
})
