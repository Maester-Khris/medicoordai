import { useState, useEffect, useRef } from 'react'
import { useLocation, useNavigate } from 'react-router-dom'
import type { Facility, Message, Session, ConversationsCache, GeocodeResult, TappedAnswer } from '@shared/types'
import type { SendResult } from '../hooks/useConversations'
import { MapPanel } from '../components/map'
import { MapNavBar } from '../components/map/components/MapNavBar'
import { EmergencyCall } from '../components/EmergencyCall'
import { ChatPanel } from './subcomponent/ChatPanel'
import { CollapsedChatEntry } from './subcomponent/CollapsedChatEntry'
import { LoginModal } from '../components/auth/LoginModal'
import { UserMenu } from '../components/auth/UserMenu'
import { WebNavBar } from '../components/WebNavBar'
import { useAuth } from '../auth/useAuth'
import { useProfile } from '../hooks/useProfile'
import { useGeolocation } from '../hooks/useGeolocation'
import { useConfig } from '../hooks/useConfig'
import { useTriageState } from '../hooks/useTriageState'
import { useMapNavView } from '../hooks/useMapNavView'
import { useChatNavKey, useChatStateStore } from '../hooks/useChatStateStore'
import { lookupUrl, readLookupAnchor, type LookupAnchor } from '../lib/lookupAnchor'
import { initialChatOpen } from '../lib/chatLayout'
import { readPinLabel } from '../lib/nearestFirst'
import { readInitialPrompt } from '../lib/initialPrompt'

interface HomeProps {
  facilities: Facility[]
  facilitiesLoading: boolean
  conversationsCache: ConversationsCache | null
  sendMessage: (sessionId: string, content: string, coords?: { lat: number; lng: number } | null, answer?: TappedAnswer) => Promise<SendResult>
  createSession: (firstMessage: string) => Promise<Session | null>
  loadOlderMessages: (sessionId: string, beforeId: string) => Promise<Message[]>
  busyUntil: number | null
}

const GLASS_PANEL: React.CSSProperties = {
  background: 'rgba(10, 29, 39, 0.82)',
  backdropFilter: 'blur(16px)',
  WebkitBackdropFilter: 'blur(16px)',
  border: '1px solid rgba(28, 70, 89, 0.55)',
  boxShadow: '0 20px 40px -15px rgba(3, 10, 14, 0.7)',
  borderRadius: 12,
}

export default function Home({ facilities, facilitiesLoading, conversationsCache, sendMessage, createSession, loadOlderMessages, busyUntil }: HomeProps) {
  const { user, isGuest } = useAuth()
  const { profile } = useProfile()
  const geo = useGeolocation()
  const { lookup_enabled: lookupEnabled, chat_restore_mode: restoreMode } = useConfig()
  const store = useChatStateStore(restoreMode)
  const { triage, applyTriageResult, changeMode, selectFacility, reset: triageReset } = useTriageState(store)
  const [sessionKey, setSessionKey] = useState(0)
  const { navKey, promoteDraft } = useChatNavKey(store, sessionKey)
  const mapNav = useMapNavView({ facilities, userCoords: geo.coords, sessionId: navKey, store })
  const location = useLocation()
  const navigate = useNavigate()
  const [lookupPin, setLookupPin] = useState<LookupAnchor | null>(readLookupAnchor)
  const [lookupLabel, setLookupLabel] = useState<string | null>(() => readPinLabel(location.state))
  // Text handed from the map bar ("Open symptom chat") or landing hero; the visitor sends it.
  const [chatPrefill, setChatPrefill] = useState<{ text: string; id: number } | null>(() => {
    const prompt = readInitialPrompt(location.state)
    return prompt ? { text: prompt, id: 1 } : null
  })
  const [isModalOpen, setIsModalOpen] = useState(false)
  const [modalTab, setModalTab] = useState<"signin" | "signup">("signin")
  const [chatOpen, setChatOpen] = useState(() => readInitialPrompt(location.state) !== null || initialChatOpen(lookupPin))
  // Set when the visitor collapses the chat themselves, so the rail takes focus from the hidden button.
  const [collapsedByVisitor, setCollapsedByVisitor] = useState(false)
  const chatWrapperRef = useRef<HTMLDivElement>(null)
  const prevChatOpenRef = useRef(chatOpen)

  const handleAddressChange = (result: GeocodeResult): void => {
    setLookupPin({ lat: result.lat, lng: result.lng })
    setLookupLabel(result.label)
    // Through the router, so its history state stays intact: rounded coordinates in the URL (never the typed
    // text) and the label in navigation state, which survives a reload.
    navigate(lookupUrl(result.lat, result.lng), { replace: true, state: { label: result.label } })
  }

  useEffect(() => {
    // Move keyboard focus into the chat input only when opening from the collapsed rail.
    if (chatOpen && !prevChatOpenRef.current) {
      chatWrapperRef.current?.querySelector<HTMLElement>('textarea, input')?.focus()
    }
    prevChatOpenRef.current = chatOpen
  }, [chatOpen])

  const handleOpenChatWith = (text: string): void => {
    setCollapsedByVisitor(false)
    setChatOpen(true)
    setChatPrefill(previous => ({ text, id: (previous?.id ?? 0) + 1 }))
  }

  const handleNewConversation = () => {
    store.startDraft()
    triageReset()
    setSessionKey(k => k + 1)
  }

  const openSignIn = () => { setModalTab("signin"); setIsModalOpen(true) }
  const openSignUp = () => { setModalTab("signup"); setIsModalOpen(true) }

  useEffect(() => {
    if (!user) geo.setCoords(null)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [user])

  return (
    <div className="flex flex-col h-screen" style={{ background: '#061219' }}>
      <LoginModal isOpen={isModalOpen} onClose={() => setIsModalOpen(false)} defaultTab={modalTab} />

      <WebNavBar
        rightContent={isGuest ? null : user ? (
          <UserMenu />
        ) : (
          <>
            <button
              className="text-label-md font-medium transition-colors"
              style={{ color: '#7AA0B0', background: 'none', border: 'none', cursor: 'pointer' }}
              onMouseEnter={e => ((e.currentTarget as HTMLElement).style.color = '#E2F1F5')}
              onMouseLeave={e => ((e.currentTarget as HTMLElement).style.color = '#7AA0B0')}
              onClick={openSignIn}
            >
              Sign in
            </button>
            <button
              className="flex items-center gap-2 text-label-md font-semibold transition-all active:scale-95"
              style={{
                padding: '8px 18px',
                color: '#061219',
                background: '#48F6C1',
                border: 'none',
                borderRadius: 8,
                cursor: 'pointer',
              }}
              onMouseEnter={e => ((e.currentTarget as HTMLElement).style.background = '#3ce0ad')}
              onMouseLeave={e => ((e.currentTarget as HTMLElement).style.background = '#48F6C1')}
              onClick={openSignUp}
            >
              Get started
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                <path d="M5 12h14M12 5l7 7-7 7" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
              </svg>
            </button>
          </>
        )}
      />

      {/* Body — sidebar left (40%) + map right (60%) */}
      <div className="flex flex-1 overflow-hidden" style={{ padding: '12px 16px 12px', gap: 12 }}>

        {!chatOpen && (
          <CollapsedChatEntry
            onOpen={() => { setCollapsedByVisitor(false); setChatOpen(true) }}
            // The address box needs the lookup route, so it only appears when lookup is on.
            onAddressChange={lookupEnabled ? handleAddressChange : undefined}
            currentLabel={lookupLabel}
            focusOnMount={collapsedByVisitor}
          />
        )}

        {/* Chat sidebar — LEFT, 25% */}
        <div
          ref={chatWrapperRef}
          className="flex-[1] overflow-hidden relative min-w-[260px] motion-safe:transition-[flex] motion-safe:duration-200"
          style={chatOpen ? GLASS_PANEL : { ...GLASS_PANEL, display: 'none' }}
        >
          <ChatPanel
            key={sessionKey}
            user={user}
            cache={conversationsCache}
            sendMessage={sendMessage}
            createSession={createSession}
            loadOlderMessages={loadOlderMessages}
            geo={geo}
            profile={profile}
            triage={triage}
            onTriageResult={applyTriageResult}
            onModeChange={mode => { void changeMode(mode) }}
            onSelectFacility={selectFacility}
            onNewConversation={handleNewConversation}
            // Not handleNewConversation: that remounts the panel and would lose the chosen chat.
            onSwitchConversation={nextId => {
              // Restore on: the chat shows its own saved state. Off: the result is cleared, as before.
              if (restoreMode !== 'enforce') triageReset()
              store.activate(nextId)
            }}
            onSessionCreated={promoteDraft}
            // Collapsing belongs to lookup arrivals; everyone else keeps the chat as it was.
            onCollapse={lookupPin !== null ? () => { setCollapsedByVisitor(true); setChatOpen(false) } : undefined}
            busyUntil={busyUntil}
            prefill={chatPrefill}
          />
        </div>

        {/* Map panel — RIGHT, 75% */}
        <div className="flex-[3] overflow-hidden relative" style={GLASS_PANEL}>
          <MapPanel
            facilities={facilities}
            facilitiesLoading={facilitiesLoading}
            triage={triage}
            // Opening or collapsing the chat changes the map width; Leaflet only notices when told.
            sizeVersion={chatOpen ? 1 : 0}
            onClear={handleNewConversation}
            onModeChange={mode => { void changeMode(mode) }}
            lookupAnchorOverride={lookupPin}
            lookupLabelOverride={lookupLabel}
            // lifts the legend above the 911 button, which has the bottom left corner
            bottomInset={60}
            mapView={mapNav.mapView}
            onMapViewChange={mapNav.onMapViewChange}
          />
          {mapNav.showBar && (
            <div
              data-testid="map-nav"
              style={{ position: 'absolute', left: 484, right: 64, bottom: 12, zIndex: 1000, maxHeight: 'calc(100% - 120px)', overflowY: 'auto' }}
            >
              <MapNavBar mode={mapNav.mode} nav={mapNav.nav} facilities={facilities} onOpenChat={handleOpenChatWith} draftResetKey={sessionKey} />
            </div>
          )}
          <div
            data-testid="map-emergency"
            style={{
              position: 'absolute',
              bottom: 12,
              left: 12,
              zIndex: 1000,
              width: 260,
              // leaves the filter chips at the top clear when the panel is open on a short screen
              maxHeight: 'calc(100% - 120px)',
              overflowY: 'auto',
              background: '#061219',
              borderRadius: 10,
            }}
          >
            <EmergencyCall variant="primary" sessionId={triage.sessionId} />
          </div>
        </div>
      </div>

      {/* Footer */}
      <div
        className="flex-none flex items-center justify-center px-8"
        style={{
          height: 28,
          fontSize: 11,
          borderTop: '0.5px solid rgba(28, 70, 89, 0.5)',
          color: '#7AA0B0',
        }}
      >
        <span style={{ fontFamily: 'var(--font-mono)', letterSpacing: '0.04em' }}>
          MediCoord AI · Health Tech Platform
        </span>
      </div>
    </div>
  )
}
