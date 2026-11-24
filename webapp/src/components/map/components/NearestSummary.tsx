interface NearestSummaryProps {
  shownCount: number
  radiusM: number | null
  /** Display name of the active type chip, used when nothing is found. */
  categoryLabel: string
  /** Next limit in the 3 -> 5 -> 10 progression, or null when the next press reveals all within 10 km. */
  nextLimit?: number | null
  onShowMore: () => void
}

// Mirrors the glass panel used by the other map overlays.
const PANEL_STYLE = {
  display: 'flex',
  alignItems: 'center',
  gap: 10,
  padding: '6px 6px 6px 12px',
  borderRadius: 999,
  background: 'rgba(10, 29, 39, 0.82)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  border: '1px solid rgba(28, 70, 89, 0.55)',
  color: '#7AA0B0',
  fontSize: 11,
  fontWeight: 600,
  width: 'fit-content',
} as const

function kmLabel(radiusM: number | null): string {
  return `${(radiusM ?? 0) / 1000} km`
}

export function NearestSummary({ shownCount, radiusM, categoryLabel, nextLimit = null, onShowMore }: NearestSummaryProps) {
  const subject = categoryLabel === 'All' ? 'places' : `${categoryLabel} places`
  const text = shownCount === 0
    ? `No ${subject} within ${kmLabel(radiusM)}`
    : `${shownCount} nearest within ${kmLabel(radiusM)}`
  const buttonLabel = nextLimit !== null ? `Show more nearby (${nextLimit})` : 'Show all within 10 km'
  return (
    <div style={PANEL_STYLE}>
      <span>{text}</span>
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
    </div>
  )
}
