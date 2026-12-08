/**
 * Extracts a trimmed non-empty `initialPrompt` passed via React Router navigation state
 * (e.g., from the landing hero chat form into `/app`). Returns null if absent or blank.
 */
export function readInitialPrompt(state: unknown): string | null {
  if (!state || typeof state !== 'object') return null
  const raw = (state as { initialPrompt?: unknown }).initialPrompt
  if (typeof raw !== 'string') return null
  const trimmed = raw.trim()
  return trimmed.length > 0 ? trimmed : null
}
