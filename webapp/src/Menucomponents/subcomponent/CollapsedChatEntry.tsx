import type { CSSProperties } from 'react'

export interface CollapsedChatEntryProps {
  onOpen: () => void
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

const LABEL_STYLE: CSSProperties = {
  writingMode: 'vertical-rl',
  fontSize: 11,
  color: '#7AA0B0',
  letterSpacing: '0.06em',
}

export function CollapsedChatEntry({ onOpen }: CollapsedChatEntryProps) {
  return (
    <div style={RAIL_STYLE}>
      <style>{'.collapsed-chat-btn:focus-visible { outline: 2px solid #48F6C1; outline-offset: 2px; }'}</style>
      <button
        type="button"
        aria-label="Open conversation"
        className="collapsed-chat-btn"
        style={BUTTON_STYLE}
        onClick={onOpen}
      >
        <svg
          width="20"
          height="20"
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="2"
          strokeLinecap="round"
          strokeLinejoin="round"
          aria-hidden="true"
        >
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z" />
        </svg>
      </button>
      <span style={LABEL_STYLE}>Chat</span>
    </div>
  )
}
