import { useState } from 'react'
import type { ChangeEvent, CSSProperties, FormEvent, KeyboardEvent } from 'react'
import type { Facility, MapNavMode } from '../../../../../shared/types'
import type { UseMapNavResult } from '../../../hooks/useMapNav'
import { postGeocode } from '../../../lib/geocode'
import { EMERGENCY_COPY } from '../../../lib/emergency'

interface MapNavBarProps {
  mode: MapNavMode
  nav: UseMapNavResult
  facilities: readonly Facility[]
  onOpenChat: (prefill: string) => void
  draftResetKey?: number
}

export function MapNavBar(props: MapNavBarProps) {
  const { mode, nav, facilities, onOpenChat, draftResetKey = 0 } = props

  const [text, setText] = useState('')
  const [lastQuery, setLastQuery] = useState('')
  const [anchor, setAnchor] = useState<{ lat: number; lng: number; label: string } | null>(null)
  const [placeOpen, setPlaceOpen] = useState(false)
  const [placeText, setPlaceText] = useState('')
  const [placeError, setPlaceError] = useState<string | null>(null)
  const [finding, setFinding] = useState(false)
  const [seenResetKey, setSeenResetKey] = useState(draftResetKey)
  if (seenResetKey !== draftResetKey) {
    setSeenResetKey(draftResetKey)
    setText('')
  }

  if (mode === 'off') {
    return null
  }

  const handleSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const q = text.trim()
    if (!q) return
    setLastQuery(q)
    nav.submit(q, anchor ? { lat: anchor.lat, lng: anchor.lng } : null)
    setText('')
  }

  const handleInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    setText(e.target.value)
  }

  const handlePlaceInputChange = (e: ChangeEvent<HTMLInputElement>) => {
    setPlaceText(e.target.value)
  }

  const handlePlaceKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter') {
      e.preventDefault()
      void handleFindPlace()
    }
  }

  const handleFindPlace = async () => {
    const trimmed = placeText.trim()
    if (!trimmed) return
    setFinding(true)
    setPlaceError(null)
    try {
      const result = await postGeocode(trimmed)
      setAnchor({ lat: result.lat, lng: result.lng, label: result.label })
      setPlaceOpen(false)
      setPlaceText('')
    } catch {
      setPlaceError("Couldn't find that place.")
    } finally {
      setFinding(false)
    }
  }

  const handleRemoveAnchor = () => {
    setAnchor(null)
  }

  const atIndex = text.lastIndexOf('@')
  const showSuggestions = atIndex >= 0
  const query = showSuggestions ? text.slice(atIndex + 1).toLowerCase() : ''
  const suggestions: string[] = []

  if (showSuggestions) {
    if ('facilities'.startsWith(query)) {
      suggestions.push('@facilities')
    }
    for (const f of facilities) {
      if (f.name && f.name.toLowerCase().includes(query)) {
        suggestions.push(f.name)
      }
    }
  }

  const handleSuggestionClick = (insertion: string) => {
    // The word "facilities" is inserted without its @; a facility name is inserted as written.
    const newText = text.slice(0, atIndex) + (insertion === '@facilities' ? 'facilities' : insertion) + ' '
    setText(newText)
  }

  const barStyle: CSSProperties = {
    width: '100%',
    boxSizing: 'border-box',
    background: 'rgba(6,18,25,0.95)',
    border: '1px solid rgba(28,70,89,0.6)',
    borderRadius: 12,
    color: '#E2F1F5',
    padding: 12,
    display: 'flex',
    flexDirection: 'column',
    gap: 8,
    maxHeight: '100%',
    overflowY: 'auto',
  }

  const inputStyle: CSSProperties = {
    background: 'rgba(255,255,255,0.08)',
    border: '1px solid rgba(28,70,89,0.6)',
    borderRadius: 8,
    color: '#E2F1F5',
    padding: '8px 12px',
    fontSize: 14,
    width: '100%',
    boxSizing: 'border-box',
    minHeight: 36,
  }

  const buttonStyle: CSSProperties = {
    background: 'rgba(72,246,193,0.15)',
    border: '1px solid #48F6C1',
    borderRadius: 8,
    color: '#48F6C1',
    padding: '8px 16px',
    fontSize: 14,
    cursor: 'pointer',
    minHeight: 36,
    minWidth: 36,
    flexShrink: 0,
  }

  const chipStyle: CSSProperties = {
    background: 'rgba(72,246,193,0.15)',
    border: '1px solid #48F6C1',
    borderRadius: 16,
    color: '#48F6C1',
    padding: '4px 12px',
    fontSize: 12,
    display: 'inline-flex',
    alignItems: 'center',
    gap: 6,
    minHeight: 28,
  }

  const mutedStyle: CSSProperties = {
    color: '#7AA0B0',
  }

  const redFlagStyle: CSSProperties = {
    background: 'rgba(255,123,147,0.15)',
    border: '1px solid #FF7B93',
    borderRadius: 8,
    color: '#FF7B93',
    padding: 12,
  }

  const alertStyle: CSSProperties = {
    color: '#FF7B93',
    margin: 0,
  }

  return (
    <div style={barStyle}>
      <form onSubmit={handleSubmit} style={{ display: 'flex', gap: 8, flexWrap: 'nowrap', alignItems: 'center' }}>
        <input
          type="text"
          aria-label="Ask the map"
          placeholder="Ask the map…"
          maxLength={500}
          value={text}
          onChange={handleInputChange}
          style={{ ...inputStyle, flex: 1, minWidth: 0 }}
        />
        <button type="submit" style={buttonStyle}>Go</button>
        <button
          type="button"
          onClick={() => setPlaceOpen(!placeOpen)}
          style={buttonStyle}
        >
          @location
        </button>
      </form>

      {showSuggestions && suggestions.length > 0 && (
        <ul role="listbox" style={{ listStyle: 'none', padding: 0, margin: 0, maxHeight: 160, overflow: 'auto' }}>
          {suggestions.slice(0, 5).map((s, idx) => (
            <li
              key={idx}
              role="option"
              onClick={() => handleSuggestionClick(s)}
              onKeyDown={e => { if (e.key === 'Enter') handleSuggestionClick(s) }}
              style={{
                padding: '8px 12px',
                cursor: 'pointer',
                background: 'rgba(255,255,255,0.04)',
                borderBottom: '1px solid rgba(28,70,89,0.3)',
                color: '#E2F1F5',
              }}
            >
              {s}
            </li>
          ))}
        </ul>
      )}

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
        {placeOpen && (
          <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center', width: '100%' }}>
            <input
              type="text"
              aria-label="Place or address"
              placeholder="Place or address"
              value={placeText}
              onChange={handlePlaceInputChange}
              onKeyDown={handlePlaceKeyDown}
              style={{ ...inputStyle, flex: 1, minWidth: 200 }}
            />
            <button
              type="button"
              onClick={() => void handleFindPlace()}
              disabled={finding}
              style={buttonStyle}
            >
              {finding ? 'Finding…' : 'Find place'}
            </button>
          </div>
        )}

        {placeError && (
          <p role="alert" style={alertStyle}>
            {placeError}
          </p>
        )}

        {anchor && (
          <div style={{ ...chipStyle, gap: 8 }}>
            <span>{anchor.label}</span>
            <button
              type="button"
              aria-label="Remove place"
              onClick={handleRemoveAnchor}
              style={{
                background: 'transparent',
                border: 'none',
                color: '#48F6C1',
                cursor: 'pointer',
                fontSize: 18,
                lineHeight: 1,
                padding: 0,
                minHeight: 'auto',
                minWidth: 'auto',
              }}
            >
              ×
            </button>
          </div>
        )}
      </div>

      {nav.status === 'pending' && (
        <p role="status" style={mutedStyle}>Working…</p>
      )}

      {nav.answer !== null && (
        <p data-testid="map-nav-answer" style={{ margin: 0 }}>{nav.answer}</p>
      )}

      {nav.appliedChips.length > 0 && (
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {nav.appliedChips.map((chip, i) => (
            <div key={i} style={chipStyle}>
              <span>{chip}</span>
              <button
                type="button"
                aria-label={`Remove ${chip}`}
                onClick={() => nav.removeChip(i)}
                style={{
                  background: 'transparent',
                  border: 'none',
                  color: '#48F6C1',
                  cursor: 'pointer',
                  fontSize: 18,
                  lineHeight: 1,
                  padding: 0,
                  minHeight: 'auto',
                  minWidth: 'auto',
                }}
              >
                ×
              </button>
            </div>
          ))}
        </div>
      )}

      {nav.canUndo && (
        <button type="button" onClick={() => nav.undo()} style={buttonStyle}>
          Undo
        </button>
      )}

      {nav.alternatives.length > 0 && (
        <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
          {nav.alternatives.map((alt, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => nav.runAlternative(alt)}
              style={buttonStyle}
            >
              {alt.label}
            </button>
          ))}
        </div>
      )}

      {nav.status === 'red_flag' && (
        <div data-testid="map-nav-redflag" role="alert" style={redFlagStyle}>
          <p style={{ margin: '0 0 8px 0', fontWeight: 600 }}>{EMERGENCY_COPY.title}</p>
          {nav.hospitals.map((h, idx) => (
            <div key={idx} style={{ marginBottom: 4 }}>
              <span>{h.name}</span>
              {typeof h.distanceKm === 'number' && (
                <span style={{ ...mutedStyle, marginLeft: 8 }}> · {h.distanceKm.toFixed(1)} km</span>
              )}
            </div>
          ))}
          <button
            type="button"
            onClick={() => onOpenChat(lastQuery)}
            style={{ ...buttonStyle, marginTop: 8 }}
          >
            Open symptom chat
          </button>
        </div>
      )}

      {['unavailable', 'empty', 'rejected'].includes(nav.status) && (
        <button
          type="button"
          onClick={() => onOpenChat(lastQuery)}
          style={buttonStyle}
        >
          Ask in symptom chat
        </button>
      )}
    </div>
  )
}
