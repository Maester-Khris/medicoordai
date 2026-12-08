import { useCallback, useRef, useState } from "react"
import type { ChatSessionState } from "../../../shared/types"
import { INACTIVE_TRIAGE } from "../components/map/config/constants"
import { defaultMapView } from "../lib/mapView"

export const DRAFT_CHAT_ID = "draft"

export type ChatRestoreMode = "off" | "enforce"

function emptySlot(): ChatSessionState {
  return { triage: INACTIVE_TRIAGE, mapView: defaultMapView(), undoSnapshot: null, summaries: {}, pendingQuestion: null }
}

export interface ChatStateStore {
  activeId: string
  active: ChatSessionState
  /** The slot that holds this chat's state: its own id when restore is on, the one shared slot when off. */
  ownerOf(chatId: string | null | undefined): string
  read(chatId: string): ChatSessionState
  write(chatId: string, patch: Partial<ChatSessionState>): void
  activate(chatId: string): void
  /** The draft chat got its session id: its slot moves there. */
  promote(sessionId: string): void
  /** Discard the current draft slot and start a fresh empty draft. */
  startDraft(): void
}

// Per-chat state lives in browser memory only: a reload starts empty, nothing goes to the URL or to storage.
export function useChatStateStore(mode: ChatRestoreMode): ChatStateStore {
  const slots = useRef(new Map<string, ChatSessionState>())
  const activeRef = useRef(DRAFT_CHAT_ID)
  const [, setVersion] = useState(0)
  const rerender = useCallback(() => setVersion(v => v + 1), [])

  const ownerOf = useCallback(
    (chatId: string | null | undefined) => (mode === "enforce" && chatId ? chatId : DRAFT_CHAT_ID),
    [mode],
  )
  const read = useCallback((chatId: string) => slots.current.get(chatId) ?? emptySlot(), [])

  const write = useCallback((chatId: string, patch: Partial<ChatSessionState>) => {
    slots.current.set(chatId, { ...(slots.current.get(chatId) ?? emptySlot()), ...patch })
    if (chatId === activeRef.current) rerender()
  }, [rerender])

  const activate = useCallback((chatId: string) => {
    const owner = ownerOf(chatId)
    if (owner === activeRef.current) return
    activeRef.current = owner
    rerender()
  }, [ownerOf, rerender])

  const promote = useCallback((sessionId: string) => {
    if (mode !== "enforce") return
    const draft = slots.current.get(DRAFT_CHAT_ID)
    slots.current.delete(DRAFT_CHAT_ID)
    if (draft) slots.current.set(sessionId, draft)
    if (activeRef.current === DRAFT_CHAT_ID) activeRef.current = sessionId
    rerender()
  }, [mode, rerender])

  const startDraft = useCallback(() => {
    slots.current.delete(DRAFT_CHAT_ID)
    activeRef.current = DRAFT_CHAT_ID
    rerender()
  }, [rerender])

  return { activeId: activeRef.current, active: read(activeRef.current), ownerOf, read, write, activate, promote, startDraft }
}

// The key the map-nav hook resets on. A draft that gets its session id keeps the draft's key, so the
// chips and the undo of the first plan survive the promotion; "epoch" separates one draft from the next.
export function useChatNavKey(store: ChatStateStore, epoch: number): { navKey: string; promoteDraft: (sessionId: string) => void } {
  const aliases = useRef(new Map<string, string>())
  const draftKey = `draft-${epoch}`
  const promoteDraft = useCallback((sessionId: string) => {
    aliases.current.set(sessionId, draftKey)
    store.promote(sessionId)
  }, [store, draftKey])
  const navKey = aliases.current.get(store.activeId) ?? (store.activeId === DRAFT_CHAT_ID ? draftKey : store.activeId)
  return { navKey, promoteDraft }
}
