import type { GuestEventRequest, TravelModeKey } from "@shared/types"
import { apiFetch } from "./apiClient"
import { getConfig } from "./config"

const MAX_DURATION_MS = 120000
const sentForSession = new Set<string>()

async function send(body: GuestEventRequest): Promise<void> {
  try {
    // keepalive: a 911 tap opens the dialer, which can suspend the page before the request leaves
    await apiFetch("/events", { method: "POST", body: JSON.stringify(body), keepalive: true })
  } catch {
    // the event is a measurement, not a feature: a failure must not disturb the user
  }
}

/** Tells the backend a real road route was drawn. Sent at most once per session; never throws. */
export async function postRouteDrawn(sessionId: string, mode: TravelModeKey): Promise<void> {
  const config = await getConfig()
  if (!config.demo_mode || sentForSession.has(sessionId)) return
  sentForSession.add(sessionId)
  await send({ type: "route_drawn", session_id: sessionId, mode })
}

/** How long a travel-mode change took, from the click to the redraw. Never throws. */
export async function postModeChanged(
  sessionId: string,
  mode: TravelModeKey,
  durationMs: number,
): Promise<void> {
  const config = await getConfig()
  if (!config.demo_mode) return
  const duration_ms = Math.min(MAX_DURATION_MS, Math.max(0, Math.round(durationMs)))
  await send({ type: "mode_changed", session_id: sessionId, mode, duration_ms })
}

/** Tells the backend a manual link in the situation summary was tapped. Never throws. */
export async function postSummaryLinkTapped(sessionId: string, elementId: string): Promise<void> {
  const config = await getConfig()
  if (!config.demo_mode) return
  await send({ type: "summary_link_tapped", session_id: sessionId, element_id: elementId })
}

async function sendDemoEvent(body: GuestEventRequest): Promise<void> {
  try {
    const config = await getConfig()
    if (!config.demo_mode) return
    await send(body)
  } catch {
    // getConfig failure must not disturb the user
  }
}

/** Tells the backend a visitor tapped directions. Sent on every tap; never throws. */
export async function postDirectionsTapped(sessionId: string | null): Promise<void> {
  await sendDemoEvent(sessionId === null ? { type: "directions_tapped" } : { type: "directions_tapped", session_id: sessionId })
}

/** Tells the backend a visitor tapped the 911 control. Sent on every tap; never throws. */
export async function postCallEmergencyTapped(sessionId: string | null): Promise<void> {
  await sendDemoEvent(sessionId === null ? { type: "call_911_tapped" } : { type: "call_911_tapped", session_id: sessionId })
}

/** How long an address lookup took, from submit to nearby places on screen. Never throws. */
export async function postLookupShown(durationMs: number): Promise<void> {
  const duration_ms = Math.min(MAX_DURATION_MS, Math.max(0, Math.round(durationMs)))
  await sendDemoEvent({ type: "lookup_shown", duration_ms })
}
