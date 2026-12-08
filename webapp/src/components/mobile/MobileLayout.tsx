// webapp/src/components/mobile/MobileLayout.tsx
import { useState, useCallback, useEffect, useMemo, useRef } from 'react'
import { useConfig } from "../../hooks/useConfig"
import { FALLBACK_NOTICE, requestLocation, resolveDemoCoords } from "../../lib/demoLocation"
import type {
  Facility,
  Message,
  Session,
  ConversationsCache,
  TriageResult,
  TravelModeKey,
  AnswerQuestion,
  AnswerOption,
  TappedAnswer,
} from '@shared/types'
import { AnswerButtons } from '../chat/AnswerButtons'
import { MapPanel } from '../map'
import { MapNavBar } from '../map/components/MapNavBar'
import { useMapNavView } from '../../hooks/useMapNavView'
import { useChatNavKey, useChatStateStore } from '../../hooks/useChatStateStore'
import { MobileTopBar } from './MobileTopBar'
import { DrawerMenu } from './DrawerMenu'
import { BottomNavBar, type MobileTab } from './BottomNavBar'
import { BottomSheet } from './BottomSheet'
import { FacilityCardPanel } from './FacilityCardPanel'
import { FacilityList } from './FacilityList'
import { useAuth } from '../../auth/useAuth'
import { nextHighlightRequest, type HighlightRequest } from '../../lib/highlightRequest'
import { useSheetGeometry } from '../../hooks/useSheetGeometry'
import { stateForTab, tabForState, type SheetState } from '../../lib/sheetState'
import { useGeolocation } from '../../hooks/useGeolocation'
import { useTriageState } from '../../hooks/useTriageState'
import { useNextActions } from '../../hooks/useNextActions'
import type { SendResult } from '../../hooks/useConversations'
import { failureMessage } from '../../lib/sendFailure'
import { busyMessage } from '../../lib/busy'
import { readLookupAnchor } from '../../lib/lookupAnchor'

interface MobileLayoutProps {
  facilities: Facility[]
  facilitiesLoading: boolean
  conversationsCache: ConversationsCache | null
  sendMessage: (
    sessionId: string,
    content: string,
    coords?: { lat: number; lng: number } | null,
    answer?: TappedAnswer
  ) => Promise<SendResult>
  createSession: (firstMessage: string) => Promise<Session | null>
  loadOlderMessages: (sessionId: string, beforeId: string) => Promise<Message[]>
  busyUntil: number | null
  initialPrompt?: string | null
}

type ProgressStage = 'idle' | 'typing' | 'analyzing' | 'complete'

function stripToolNarration(content: string): string {
  return content
    .replace(/I'm going to call[\s\S]*?triage_response\([^)]*\)\s*/gi, '')
    .trim()
}

// The vertical legend needs about this much map height above the sheet, below the filter chips.
const LEGEND_MIN_MAP_HEIGHT = 300

const FALLBACK_STARTERS = ['I have a fever', 'Chest pain', 'Sore throat', 'Dizziness']

export function MobileLayout({
  facilities,
  facilitiesLoading,
  sendMessage,
  createSession,
  busyUntil,
  initialPrompt = null,
}: MobileLayoutProps) {
  const { user, isGuest } = useAuth()
  const config = useConfig()
  const [usingFallbackLocation, setUsingFallbackLocation] = useState(false)
  const [lookupAnchor] = useState(readLookupAnchor)
  const geo = useGeolocation()
  const store = useChatStateStore(config.chat_restore_mode)
  const { triage, applyTriageResult, changeMode, reset: triageReset } = useTriageState(store)

  // Chat state (previously in AiAssistantTab)
  const [activeSessionId, setActiveSessionId] = useState<string | null>(null)
  // Directions and 911 taps are credited to the chat that produced the result on screen.
  const tapSessionId = triage.active ? triage.sessionId : activeSessionId
  const { getDirections } = useNextActions(tapSessionId)
  const [messages, setMessages] = useState<Message[]>([])
  const [omniValue, setOmniValue] = useState(() => initialPrompt ?? '')
  const [progressStage, setProgressStage] = useState<ProgressStage>('idle')
  const [pendingQuestion, setPendingQuestion] = useState<{ question: AnswerQuestion; messageId: string; label: string } | null>(null)
  const [chosenId, setChosenId] = useState<string | null>(null)
  const [answerKey, setAnswerKey] = useState(0)
  const [draftResetKey, setDraftResetKey] = useState(0)
  // Counts "New conversation": a reply sent before the latest one must not reach the screen.
  const conversationRef = useRef(0)

  // Nav
  const [sheetState, setSheetState] = useState<SheetState>(() => (initialPrompt ? 'half' : 'peek'))
  const geometry = useSheetGeometry()
  const [highlightRequest, setHighlightRequest] = useState<HighlightRequest | null>(null)
  const [nearestPlaceIds, setNearestPlaceIds] = useState<string[] | null>(null)
  const [isDrawerOpen, setIsDrawerOpen] = useState(false)
  const { navKey, promoteDraft } = useChatNavKey(store, conversationRef.current)
  const mapNav = useMapNavView({ facilities, userCoords: geo.coords, sessionId: navKey, store })

  // While the map's nearest view is active, the list shows only those facilities in the same distance order.
  const listedFacilities = useMemo(() => {
    if (nearestPlaceIds === null) return facilities
    const byId = new Map(facilities.filter(f => f.id != null).map(f => [f.id as string, f]))
    return nearestPlaceIds.flatMap(id => byId.get(id) ?? [])
  }, [facilities, nearestPlaceIds])

  // Mode derived from triage state
  const mode = triage.active ? 'recommendation' : 'browse'
  const isBusy = busyUntil !== null
  // While the keyboard is up the sheet is full, so the thread and the input stay above it.
  const effectiveState: SheetState = geometry.keyboardOpen ? 'full' : sheetState
  const emergentResult = triage.active && triage.severity === 'emergent'
  const heights: Record<SheetState, number> = {
    peek: Math.min(geometry.peek + (emergentResult ? 56 : 0), geometry.half - 1), // + the Call 911 strip
    half: geometry.half,
    full: geometry.full,
  }

  // Reset on user logout
  useEffect(() => {
    if (!user) geo.setCoords(null)
  }, [user]) // eslint-disable-line react-hooks/exhaustive-deps

  const handleNewConversation = useCallback(() => {
    conversationRef.current += 1
    store.startDraft()
    setDraftResetKey(k => k + 1)
    triageReset()
    setHighlightRequest(null)
    setActiveSessionId(null)
    setMessages([])
    setOmniValue('')
    setProgressStage('idle')
    setPendingQuestion(null)
    setChosenId(null)
  }, [triageReset, store])

  const handleApplyTriage = useCallback(async (
    result: TriageResult,
    coords: { lat: number; lng: number } | null,
    sessionId: string,
  ) => {
    await applyTriageResult(result, coords, sessionId)
  }, [applyTriageResult])

  const handleSend = useCallback(async (starter?: string, answer?: TappedAnswer) => {
    const text = (starter ?? omniValue).trim()
    if (!text || !user || busyUntil !== null) return
    if (answer) {
      setChosenId(answer.option_id)
    } else {
      setPendingQuestion(null)
      setChosenId(null)
      setOmniValue('')
    }
    setSheetState('full')
    // Read before any wait, so a new conversation started during one of them is noticed.
    const startedIn = conversationRef.current
    const onScreen = () => conversationRef.current === startedIn

    let coords = geo.coords
    if (!coords) coords = await requestLocation(geo.requestOnce, config)

    const located = resolveDemoCoords(coords, config)
    coords = located.coords
    setUsingFallbackLocation(located.usedFallback)

    let sid = activeSessionId
    if (!sid) {
      const session = await createSession(text)
      if (!session) {
        if (!onScreen()) return
        if (!answer) setOmniValue(text)
        setMessages(prev => [...prev, failureMessage('', user.id)])
        return
      }
      sid = session.id
      // The message is still sent if the visitor moved on; only the screen is left alone.
      if (onScreen()) { setActiveSessionId(sid); promoteDraft(sid) }
    }

    const optimisticMsg: Message = {
      id: crypto.randomUUID(),
      session_id: sid,
      user_id: user.id,
      role: 'user',
      content: text,
      created_at: new Date().toISOString(),
    }
    if (onScreen()) {
      setMessages(prev => [...prev, optimisticMsg])
      setProgressStage('typing')
    }

    const response = answer
      ? await sendMessage(sid, text, coords, answer)
      : await sendMessage(sid, text, coords)
    if (!onScreen()) return
    if (response === 'busy' || response === 'failed') {
      // Keep the text for a retry; the busy banner already explains a busy answer.
      setMessages(prev => {
        const kept = prev.filter(m => m.id !== optimisticMsg.id)
        return response === 'failed' ? [...kept, failureMessage(sid, user.id)] : kept
      })
      if (!answer) setOmniValue(text)
      setChosenId(null)
      setAnswerKey(k => k + 1)
      setProgressStage('idle')
    } else {
      const cleaned = {
        ...response.assistant_message,
        content: stripToolNarration(response.assistant_message.content),
      }
      setMessages(prev => [
        ...prev.filter(m => m.id !== optimisticMsg.id),
        optimisticMsg,
        cleaned,
      ])
      setChosenId(null)
      if (response.triage) {
        setPendingQuestion(null)
        setProgressStage('analyzing')
        await handleApplyTriage(response.triage, coords, sid)
        if (!onScreen()) return
        setProgressStage('complete')
        setTimeout(() => setProgressStage('idle'), 800)
      } else {
        setPendingQuestion(
          response.question
            ? { question: response.question, messageId: cleaned.id, label: cleaned.content }
            : null,
        )
        setProgressStage('idle')
      }
    }
  }, [omniValue, user, geo, activeSessionId, createSession, sendMessage, handleApplyTriage, config, busyUntil, promoteDraft])

  const handleModeChange = useCallback((mode: TravelModeKey) => { void changeMode(mode) }, [changeMode])

  const handleShowOnMap = useCallback((facilityId: string) => {
    setHighlightRequest(previous => nextHighlightRequest(previous, facilityId))
    setSheetState('peek')
  }, [])

  const handleTabChange = useCallback((tab: MobileTab) => setSheetState(stateForTab(tab)), [])

  const lastAssistant = [...messages].reverse().find(m => m.role === 'assistant')
  const feedback = isGuest && activeSessionId && lastAssistant
    ? { sessionId: activeSessionId, messageId: lastAssistant.id }
    : null
  const answerNode = pendingQuestion ? (
    <AnswerButtons
      key={answerKey}
      question={pendingQuestion.question}
      label={pendingQuestion.label}
      disabled={isBusy || progressStage !== 'idle'}
      chosenId={chosenId}
      onTap={(option: AnswerOption) => {
        void handleSend(option.text, {
          slot_type: pendingQuestion.question.slot_type,
          option_id: option.id,
        })
      }}
    />
  ) : null

  return (
    // Full-viewport shell — map underneath everything
    <div
      className="relative overflow-hidden"
      style={{ width: '100vw', height: '100dvh' }}
    >
      {/* Map canvas — always mounted, fills space between top bar and bottom nav */}
      <div
        style={{
          position: 'fixed',
          top: 56,    // MobileTopBar height
          bottom: 64, // BottomNavBar height
          left: 0,
          right: 0,
          zIndex: 0,
        }}
      >
        <MapPanel
          facilities={facilities}
          facilitiesLoading={facilitiesLoading}
          triage={triage}
          verticalLegend
          sizeVersion={0}
          onClear={handleNewConversation}
          onModeChange={handleModeChange}
          highlightRequest={highlightRequest}
          bottomInset={heights.peek}
          showLegend={!mapNav.showBar && geometry.free - heights.peek >= LEGEND_MIN_MAP_HEIGHT}
          onNearestPlaces={setNearestPlaceIds}
          mapView={mapNav.mapView}
          onMapViewChange={mapNav.onMapViewChange}
        />
        {mapNav.showBar && (
          <div
            data-testid="map-nav"
            style={{ position: 'absolute', left: 8, right: 8, bottom: heights.peek + 64, zIndex: 20, maxHeight: '40%', overflowY: 'auto' }}
          >
            <MapNavBar
              mode={mapNav.mode}
              nav={mapNav.nav}
              facilities={facilities}
              draftResetKey={draftResetKey}
              // The text goes in the chat box and the sheet opens; the visitor sends it.
              onOpenChat={text => { setOmniValue(text); setSheetState('half') }}
            />
          </div>
        )}
      </div>

      {/* Fixed top bar */}
      <MobileTopBar
        mode={mode}
        severity={triage.severity}
        onMenuOpen={isGuest ? undefined : () => setIsDrawerOpen(true)}
      />

      <BottomSheet
        state={effectiveState}
        onStateChange={setSheetState}
        heights={heights}
        bottomOffset={geometry.bottomOffset}
        sessionId={tapSessionId}
        messages={messages}
        answers={pendingQuestion ? { messageId: pendingQuestion.messageId, node: answerNode } : null}
        resultSlot={triage.active ? (
          <FacilityCardPanel
            feedback={feedback}
            triage={triage}
            onModeChange={handleModeChange}
            onGetDirections={(name, lat, lng) => getDirections(name, lat, lng)}
          />
        ) : null}
        listSlot={(
          <FacilityList
            facilities={listedFacilities}
            keepOrder={nearestPlaceIds !== null}
            loading={facilitiesLoading}
            origin={lookupAnchor ?? geo.coords ?? config.downtown_fallback}
            originIsFallback={lookupAnchor === null && geo.coords === null}
            onShowOnMap={handleShowOnMap}
            onDirections={getDirections}
          />
        )}
        showEmergencyStrip={triage.active && triage.severity === 'emergent'}
        hasConversation={messages.length > 0 || triage.active}
        onNewConversation={handleNewConversation}
        omniValue={omniValue}
        onOmniChange={setOmniValue}
        onSend={() => { void handleSend() }}
        inputDisabled={!user || isBusy}
        onChipSelect={v => { void handleSend(v) }}
        progressStage={progressStage}
        locationNotice={usingFallbackLocation ? FALLBACK_NOTICE : null}
        starterPrompts={config.starter_prompts.length > 0 ? config.starter_prompts : FALLBACK_STARTERS}
        busyText={isBusy ? busyMessage(busyUntil, Date.now()) : null}
      />

      {/* Fixed bottom nav */}
      <BottomNavBar activeTab={tabForState(effectiveState)} onTabChange={handleTabChange} />

      {/* Drawer menu */}
      {!isGuest && <DrawerMenu isOpen={isDrawerOpen} onClose={() => setIsDrawerOpen(false)} />}
    </div>
  )
}
