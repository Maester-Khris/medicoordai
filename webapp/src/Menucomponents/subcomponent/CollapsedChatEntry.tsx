import { useState, useRef, useEffect } from 'react'
import type { CSSProperties, FormEvent } from 'react'
import type { GeocodeResult } from '@shared/types'
import { useGeocode } from '../../hooks/useGeocode'
import type { GeocodeApiError } from '../../lib/geocode'

export interface CollapsedChatEntryProps {
  onOpen: () => void
  onAddressChange?: (result: GeocodeResult) => void
  currentLabel?: string | null
  /** Move keyboard focus to the Open conversation button on mount (set after the visitor collapses the chat). */
  focusOnMount?: boolean
}

// Mirrors GLASS_PANEL in Home.tsx without importing it to avoid a circular dependency.
const RAIL_STYLE: CSSProperties = {
  width: 56,
  height: '100%',
  flex: 'none',
  display: 'flex',
  flexDirection: 'column',
  alignItems: 'center',
  gap: 10,
  padding: '12px 0',
  background: 'rgba(10, 29, 39, 0.82)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  border: '1px solid rgba(28, 70, 89, 0.55)',
  boxShadow: '0 20px 40px -15px rgba(3, 10, 14, 0.7)',
  borderRadius: 12,
  position: 'relative',
  zIndex: 30,
}

const BUTTON_STYLE: CSSProperties = {
  width: 40,
  height: 40,
  borderRadius: '50%',
  background: '#48F6C1',
  color: '#061219',
  border: 'none',
  cursor: 'pointer',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flex: 'none',
}

const SECONDARY_BUTTON_STYLE: CSSProperties = {
  width: 38,
  height: 38,
  borderRadius: '50%',
  background: 'rgba(19, 46, 60, 0.85)',
  color: '#48F6C1',
  border: '1px solid rgba(72, 246, 193, 0.35)',
  cursor: 'pointer',
  display: 'flex',
  alignItems: 'center',
  justifyContent: 'center',
  flex: 'none',
}

const LABEL_STYLE: CSSProperties = {
  writingMode: 'vertical-rl',
  fontSize: 11,
  color: '#7AA0B0',
  letterSpacing: '0.06em',
}

const POPOVER_STYLE: CSSProperties = {
  position: 'absolute',
  top: 136,
  left: 66,
  width: 320,
  padding: 12,
  background: 'rgba(10, 29, 39, 0.96)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  border: '1px solid rgba(72, 246, 193, 0.45)',
  boxShadow: '0 20px 40px -10px rgba(3, 10, 14, 0.85)',
  borderRadius: 12,
  zIndex: 50,
}

function formatGeocodeError(error: GeocodeApiError): string {
  switch (error.code) {
    case 'not_found':
      return 'Could not find that in the GTA. Try a street address or neighbourhood.'
    case 'busy': {
      const wait = error.retryAfter !== undefined ? String(error.retryAfter) : 'a few'
      return `Too many lookups. Try again in ${wait} seconds.`
    }
    case 'daily_cap':
      return 'Lookup is busy today. Try again tomorrow, or use the chat.'
    case 'unavailable':
    case 'network':
    case 'disabled':
      return 'Lookup is unavailable right now.'
  }
}

interface AddressPopoverProps {
  currentLabel?: string | null
  onSubmitted: (result: GeocodeResult) => void
  onClose: () => void
}

// Its own component so closing it drops the typed text and any earlier error.
function AddressPopover({ currentLabel, onSubmitted, onClose }: AddressPopoverProps) {
  const [query, setQuery] = useState('')
  const { status, error, submit } = useGeocode()
  const inputRef = useRef<HTMLInputElement>(null)
  const isLoading = status === 'loading'

  useEffect(() => {
    inputRef.current?.focus()
  }, [])

  const handleSubmit = (e: FormEvent<HTMLFormElement>): void => {
    e.preventDefault()
    const trimmed = query.trim()
    if (!trimmed) return
    void submit(trimmed).then(result => {
      if (result) onSubmitted(result)
    })
  }

  return (
    <div
      style={POPOVER_STYLE}
      role="dialog"
      aria-label="Update searched address"
      onKeyDown={e => {
        if (e.key === 'Escape') {
          e.stopPropagation()
          onClose()
        }
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 8 }}>
        <span style={{ fontSize: 11, fontWeight: 700, color: '#E2F1F5' }}>Update searched address</span>
        {currentLabel && (
          <span
            style={{ fontSize: 10, color: '#7AA0B0', maxWidth: 150, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}
            title={currentLabel}
          >
            {currentLabel}
          </span>
        )}
      </div>
      <form onSubmit={handleSubmit} style={{ display: 'flex', gap: 6 }}>
        <input
          ref={inputRef}
          type="text"
          value={query}
          onChange={e => setQuery(e.target.value)}
          maxLength={120}
          aria-label="New address or neighbourhood"
          placeholder="Type a new GTA address…"
          style={{
            flex: 1,
            minWidth: 0,
            height: 34,
            padding: '0 10px',
            borderRadius: 8,
            border: '1px solid rgba(28, 70, 89, 0.85)',
            background: '#061219',
            color: '#E2F1F5',
            fontSize: 12,
            outline: 'none',
          }}
        />
        <button
          type="submit"
          disabled={isLoading || !query.trim()}
          style={{
            height: 34,
            padding: '0 12px',
            borderRadius: 8,
            border: 'none',
            background: '#48F6C1',
            color: '#061219',
            fontSize: 12,
            fontWeight: 700,
            cursor: isLoading || !query.trim() ? 'not-allowed' : 'pointer',
            opacity: isLoading || !query.trim() ? 0.5 : 1,
          }}
        >
          {isLoading ? '…' : 'Update'}
        </button>
      </form>
      {error && (
        <p role="alert" style={{ fontSize: 11, color: '#F87171', marginTop: 6, marginBottom: 0 }}>
          {formatGeocodeError(error)}
        </p>
      )}
    </div>
  )
}

export function CollapsedChatEntry({ onOpen, onAddressChange, currentLabel, focusOnMount = false }: CollapsedChatEntryProps) {
  const [addressOpen, setAddressOpen] = useState(false)
  const containerRef = useRef<HTMLDivElement>(null)
  const openButtonRef = useRef<HTMLButtonElement>(null)
  const addressButtonRef = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    // The collapse button that had focus is hidden now, so focus would otherwise fall to the page body.
    if (focusOnMount) openButtonRef.current?.focus()
  }, [focusOnMount])

  useEffect(() => {
    if (!addressOpen) return
    function handleOutside(e: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setAddressOpen(false)
      }
    }
    document.addEventListener('mousedown', handleOutside)
    return () => document.removeEventListener('mousedown', handleOutside)
  }, [addressOpen])

  const closePopover = (): void => {
    setAddressOpen(false)
    addressButtonRef.current?.focus()
  }

  return (
    <div ref={containerRef} style={RAIL_STYLE}>
      <style>{'.collapsed-chat-btn:focus-visible { outline: 2px solid #48F6C1; outline-offset: 2px; }'}</style>
      <button
        ref={openButtonRef}
        type="button"
        aria-label="Open conversation"
        className="collapsed-chat-btn"
        style={BUTTON_STYLE}
        onClick={onOpen}
      >
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      </button>
      <span style={LABEL_STYLE}>Chat</span>

      {onAddressChange && (
        <>
          <div style={{ width: 24, height: 1, background: 'rgba(28, 70, 89, 0.7)', margin: '4px 0' }} />

          <button
            ref={addressButtonRef}
            type="button"
            aria-label="Change address"
            aria-expanded={addressOpen}
            title="Change searched address"
            className="collapsed-chat-btn"
            style={{
              ...SECONDARY_BUTTON_STYLE,
              background: addressOpen ? 'rgba(72, 246, 193, 0.18)' : SECONDARY_BUTTON_STYLE.background,
              borderColor: addressOpen ? '#48F6C1' : 'rgba(72, 246, 193, 0.35)',
            }}
            onClick={() => setAddressOpen(o => !o)}
          >
            <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M21 10c0 7-9 13-9 13s-9-6-9-13a9 9 0 0 1 18 0z" />
              <circle cx="12" cy="10" r="3" />
            </svg>
          </button>
          <span style={LABEL_STYLE}>Location</span>

          {addressOpen && (
            <AddressPopover
              currentLabel={currentLabel}
              onClose={closePopover}
              onSubmitted={result => {
                onAddressChange(result)
                setAddressOpen(false)
              }}
            />
          )}
        </>
      )}
    </div>
  )
}
