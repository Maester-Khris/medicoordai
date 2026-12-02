import { useState, useEffect, useRef } from "react"
import { useAuth } from "../auth/useAuth"
import { apiFetch } from "../lib/apiClient"
import { nextBusyStep } from "../lib/busy"
import type { Message, Session, ConversationsCache, ChatMessageResponse, BusyResponse, TappedAnswer } from "@shared/types"

// 'busy': the server asked us to wait (the busy banner explains). 'failed': network error or non-OK answer.
export type SendResult = ChatMessageResponse | "busy" | "failed"

export type { Message, Session, ConversationsCache, ChatMessageResponse }

interface UseConversationsResult {
  cache: ConversationsCache | null
  loading: boolean
  error: string | null
  busyUntil: number | null
  sendMessage: (sessionId: string, content: string, coords?: { lat: number; lng: number } | null, answer?: TappedAnswer) => Promise<SendResult>
  createSession: (firstMessage: string) => Promise<Session | null>
  loadOlderMessages: (sessionId: string, beforeId: string) => Promise<Message[]>
}

export function useConversations(): UseConversationsResult {
  const { user } = useAuth()
  const [cache, setCache] = useState<ConversationsCache | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const etagRef = useRef<string | null>(null)
  const [busyUntil, setBusyUntil] = useState<number | null>(null)
  const busyTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null)

  useEffect(() => () => { if (busyTimerRef.current) clearTimeout(busyTimerRef.current) }, [])

  useEffect(() => {
    if (!user) { setCache(null); etagRef.current = null; return }

    let cancelled = false
    async function prefetch() {
      setLoading(true)
      try {
        const res = await apiFetch("/chat/sessions", {
          headers: etagRef.current ? { "If-None-Match": etagRef.current } : {},
        })
        if (res.status === 304) { setLoading(false); return }
        if (!res.ok) throw new Error(`Failed to load conversations (${res.status})`)
        const etag = res.headers.get("ETag")
        if (etag) etagRef.current = etag
        const data: ConversationsCache = await res.json()
        if (!cancelled) setCache(data)
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : "Unknown error")
      } finally {
        if (!cancelled) setLoading(false)
      }
    }

    prefetch()
    return () => { cancelled = true }
  }, [user])

  const createSession = async (firstMessage: string): Promise<Session | null> => {
    let res: Response
    try {
      res = await apiFetch("/chat/sessions", {
        method: "POST",
        body: JSON.stringify({ first_message: firstMessage }),
      })
    } catch {
      return null
    }
    if (!res.ok) return null
    const session: Session = await res.json()
    setCache((prev: ConversationsCache | null) => prev
      ? { sessions: [session, ...prev.sessions], messages: { ...prev.messages, [session.id]: [] } }
      : { sessions: [session], messages: { [session.id]: [] } }
    )
    return session
  }

  const sendMessage = async (
    sessionId: string,
    content: string,
    coords?: { lat: number; lng: number } | null,
    answer?: TappedAnswer,
  ): Promise<SendResult> => {
    // Resending is safe: a refused turn stored nothing on the server.
    for (let attempt = 0; ; attempt++) {
      let res: Response
      try {
        res = await apiFetch("/chat/message", {
          method: "POST",
          body: JSON.stringify({
            session_id: sessionId,
            content,
            ...(coords ? { lat: coords.lat, lng: coords.lng } : {}),
            ...(answer ? { answer } : {}),
          }),
        })
      } catch {
        return "failed"
      }
      if (res.status === 429) {
        const body = await res.json().catch(() => null) as BusyResponse | null
        const retryAfter = body?.retry_after ?? 60
        const step = nextBusyStep(retryAfter, attempt)
        // A timer left by an earlier busy answer must not clear the new wait early.
        if (busyTimerRef.current) clearTimeout(busyTimerRef.current)
        setBusyUntil(Date.now() + step.waitMs)
        if (step.kind === "retry") {
          await new Promise((resolve) => setTimeout(resolve, step.waitMs))
          setBusyUntil(null)
          continue
        }
        busyTimerRef.current = setTimeout(() => setBusyUntil(null), step.waitMs)
        return "busy"
      }
      if (!res.ok) return "failed"
      const data: ChatMessageResponse = await res.json()
      setCache((prev: ConversationsCache | null) => {
        if (!prev) return prev
        const existing = prev.messages[sessionId] ?? []
        return {
          ...prev,
          messages: { ...prev.messages, [sessionId]: [...existing, data.user_message, data.assistant_message] },
        }
      })
      return data
    }
  }

  const loadOlderMessages = async (sessionId: string, beforeId: string): Promise<Message[]> => {
    const res = await apiFetch(`/chat/sessions/${sessionId}/messages?before_id=${beforeId}`)
    if (!res.ok) return []
    const data: { messages: Message[] } = await res.json()
    setCache((prev: ConversationsCache | null) => {
      if (!prev) return prev
      const existing = prev.messages[sessionId] ?? []
      return {
        ...prev,
        messages: { ...prev.messages, [sessionId]: [...data.messages, ...existing] },
      }
    })
    return data.messages
  }

  return { cache, loading, error, busyUntil, sendMessage, createSession, loadOlderMessages }
}
