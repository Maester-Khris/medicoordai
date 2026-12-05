import { NEARBY_LIMIT } from '../../../lib/nearestFirst'

interface NearestSummaryProps {
  shownCount: number
  radiusM: number | null
  /** Display name of the active type chip, used when nothing is found or a single type is selected. */
  categoryLabel: string
  /** Next limit in the 3 -> 5 -> 10 progression, or null when the next press reveals all within 10 km. */
  nextLimit?: number | null
  /** True when the nearby API hit its row cap, so more matching places may exist further out. */
  limitReached?: boolean
  /** True when the search found places but the hours or wait filters removed them all. */
  filteredOut?: boolean
  onShowMore: () => void
}

// Mirrors the glass panel used by the other map overlays; wraps cleanly on narrow screens.
const PANEL_STYLE = {
  display: 'flex',
  flexWrap: 'wrap',
  alignItems: 'center',
  gap: '6px 10px',
  padding: '6px 8px 6px 12px',
  borderRadius: 16,
  background: 'rgba(10, 29, 39, 0.82)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  border: '1px solid rgba(28, 70, 89, 0.55)',
  color: '#7AA0B0',
  fontSize: 11,
  fontWeight: 600,
  width: 'fit-content',
  maxWidth: '100%',
  boxSizing: 'border-box',
} as const

// Singular and plural per type chip; "All" falls back to places.
const NOUNS: Record<string, [string, string]> = {
  Hospital: ['hospital', 'hospitals'],
  'Community care': ['community care place', 'community care places'],
  Residential: ['residential care place', 'residential care places'],
}

function kmLabel(radiusM: number | null): string {
  return `${(radiusM ?? 0) / 1000} km`
}

export function NearestSummary({
  shownCount,
  radiusM,
  categoryLabel,
  nextLimit = null,
  limitReached = false,
  filteredOut = false,
  onShowMore,
}: NearestSummaryProps) {
  const [one, many] = NOUNS[categoryLabel] ?? ['place', 'places']
  let text: string
  if (shownCount === 0) {
    // Hours and wait filters apply after the API's row limit, so an empty result cannot claim none exist.
    text = limitReached
      ? `No matching places among the ${NEARBY_LIMIT} nearest`
      : filteredOut
        ? `No matching places within ${kmLabel(radiusM)}`
        : `No ${many} within ${kmLabel(radiusM)}`
  } else if (categoryLabel === 'All') {
    text = `${shownCount} nearest within ${kmLabel(radiusM)}`
  } else {
    text = `${shownCount} nearest ${shownCount === 1 ? one : many} within ${kmLabel(radiusM)}`
  }
  const buttonLabel = nextLimit !== null
    ? `Show more nearby (${nextLimit})`
    : limitReached
      ? `Show ${NEARBY_LIMIT} nearest within 10 km`
      : 'Show all within 10 km'
  return (
    <div style={PANEL_STYLE}>
      <span>{text}</span>
      {/* With nothing to show, a wider step cannot add anything. */}
      {shownCount > 0 && (
        <button
          type="button"
          onClick={onShowMore}
          style={{
            padding: '4px 10px',
            borderRadius: 999,
            border: '1px solid #48F6C1',
            background: 'rgba(72, 246, 193, 0.12)',
            color: '#48F6C1',
            fontSize: 11,
            fontWeight: 700,
            cursor: 'pointer',
            whiteSpace: 'nowrap',
          }}
          onFocus={e => { e.currentTarget.style.outline = '2px solid #48F6C1'; e.currentTarget.style.outlineOffset = '2px' }}
          onBlur={e => { e.currentTarget.style.outline = 'none' }}
        >
          {buttonLabel}
        </button>
      )}
    </div>
  )
}
