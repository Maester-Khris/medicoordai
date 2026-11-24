import type { LookupAnchor } from './lookupAnchor'

// Lookup arrivals typed an address to see where care is, not to be asked how they feel.
export function initialChatOpen(anchor: LookupAnchor | null): boolean {
  return anchor === null
}
