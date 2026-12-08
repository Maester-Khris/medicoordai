import { useCallback, useEffect, useRef, useState } from "react"
import { postMapPlan } from "../lib/mapNav"
import { validateMapPlan } from "../lib/mapNavValidator"
import { runMapPlan, renderMapAnswer, type MapPlanOrigins } from "../lib/mapNavRun"
import type { LatLng } from "../lib/distance"
import type { Facility, MapNavMode, MapNavPlan, MapNavStep, MapViewState, MapAlternative, FacilityCandidate } from "@shared/types"

export type MapNavStatus =
  | "idle" | "pending" | "applied" | "no_match" | "rejected" | "red_flag" | "empty" | "unavailable"

export interface UseMapNavArgs {
  facilities: readonly Facility[]
  view: MapViewState
  setView: (v: MapViewState) => void
  origins: MapPlanOrigins
  sessionId: string
  mode: MapNavMode
  /** Keep each chat's undo when the visitor switches chats (the chat-restore flag). */
  restoreUndo?: boolean
}

export interface UseMapNavResult {
  submit(query: string, anchor: LatLng | null): void
  status: MapNavStatus
  answer: string | null
  alternatives: MapAlternative[]
  hospitals: FacilityCandidate[]
  undo(): void
  canUndo: boolean
  appliedChips: string[]
  removeChip(index: number): void
  runAlternative(alt: MapAlternative): void
}

function chipLabel(step: MapNavStep): string {
  switch (step.action) {
    case "set_category": {
      switch (step.category) {
        case "hospital": return "Hospitals"
        case "ambulatory": return "Community care"
        case "residential": return "Residential"
        case "all":
        default: return "All facilities"
      }
    }
    case "set_hours": {
      const base = step.filter === "open_now" ? "Open now" : step.filter === "open_24h" ? "Open 24h" : "Open weekends"
      return step.enabled ? base : `${base} off`
    }
    case "set_proximity": {
      return step.radius_km !== null ? `Within ${step.radius_km} km` : "Any distance"
    }
    case "clear_filters": return "Cleared filters"
    case "focus_facility": return "Focused facility"
    case "emphasize": return "Highlighted"
    case "center_view": return "Centered view"
    case "search_facilities": {
      return `Nearest, within ${step.radius_km} km`
    }
  }
}

const UNAVAILABLE_NOTICE = "Couldn't update the map from that."
const DOWNTOWN_LABEL = "downtown Toronto"
const EMPTY_NOTICE = "The map doesn't have that kind of place yet. Try hospitals, community care or residential care."
const NO_WALK_IN_NOTICE = "The map has no walk-in or clinic information. Nearest real options: community health centres, family health teams, and the nurse practitioner led clinic."
const REJECTED_NOTICE = "Could not update the map from that request."

interface UndoBundle { snapshot: MapViewState; plan: MapNavPlan; applied: MapViewState; chips: string[] }

export function useMapNav(args: UseMapNavArgs): UseMapNavResult {
  const { facilities, view, setView, origins, sessionId, mode, restoreUndo = false } = args

  const [status, setStatus] = useState<MapNavStatus>("idle")
  const [answer, setAnswer] = useState<string | null>(null)
  const [alternatives, setAlternatives] = useState<MapAlternative[]>([])
  const [hospitals, setHospitals] = useState<FacilityCandidate[]>([])
  const [appliedChips, setAppliedChips] = useState<string[]>([])

  const viewRef = useRef(view)
  viewRef.current = view

  const snapshotRef = useRef<MapViewState | null>(null)
  const planRef = useRef<MapNavPlan | null>(null)
  const appliedViewRef = useRef<MapViewState | null>(null)
  const requestIdRef = useRef(0)
  const prevSessionRef = useRef<string | null>(null)
  const undoByChatRef = useRef(new Map<string, UndoBundle>())
  const controllerRef = useRef<AbortController | null>(null)

  // The @location anchor arrives with submit, not with the page's origins: it is the plan's anchor until the next request.
  const anchorRef = useRef<LatLng | null>(null)
  const originsRef = useRef(origins)
  originsRef.current = origins
  // No GPS and no @location: downtown stands in as the anchor so proximity searches still work. The label is code-written.
  const effectiveOrigins = useCallback((): MapPlanOrigins => {
    const o = originsRef.current
    const anchor = anchorRef.current ?? o.anchor
    if (anchor === null && o.user === null) return { ...o, anchor: o.downtown, anchorLabel: DOWNTOWN_LABEL }
    return { ...o, anchor }
  }, [])
  const originsFlags = useCallback((): { hasUserCoords: boolean; hasAnchor: boolean } => {
    const o = effectiveOrigins()
    return { hasUserCoords: o.user !== null, hasAnchor: o.anchor !== null }
  }, [effectiveOrigins])

  const applyPlan = useCallback((plan: MapNavPlan) => {
    const { next, result } = runMapPlan(viewRef.current, plan, facilities, effectiveOrigins())
    const answerText = renderMapAnswer(result, plan)
    setAnswer(answerText)

    if (result.end === "no_match") {
      setStatus("no_match")
      setAlternatives(result.alternatives)
      return
    }

    if (result.end === "rejected") {
      setStatus("rejected")
      return
    }

    snapshotRef.current = viewRef.current
    planRef.current = plan
    appliedViewRef.current = next
    setView(next)
    const chips = plan.steps.map(chipLabel)
    setAppliedChips(chips)
    setStatus("applied")
    setAlternatives([])
  }, [facilities, effectiveOrigins, setView])

  const submit = useCallback((query: string, anchor: LatLng | null) => {
    if (mode === "off") {
      return
    }

    const requestId = ++requestIdRef.current
    anchorRef.current = anchor

    if (controllerRef.current) {
      controllerRef.current.abort()
    }
    const controller = new AbortController()
    controllerRef.current = controller

    setStatus("pending")
    setAnswer(null)
    setAlternatives([])
    setHospitals([])

    postMapPlan(
      { query, anchor: effectiveOrigins().anchor, has_user_coords: originsFlags().hasUserCoords },
      controller.signal,
    )
      .then((response) => {
        if (requestId !== requestIdRef.current) {
          return
        }

        if (response.outcome === "unavailable" || response.outcome === "empty" || (response.outcome === "plan" && response.plan === null)) {
          const outcomeStatus = response.outcome === "empty" ? "empty" : "unavailable"
          setStatus(outcomeStatus)
          if (response.outcome === "empty" && response.reason === "kind_not_in_data") {
            setAnswer(NO_WALK_IN_NOTICE)
          } else if (response.outcome === "empty") {
            setAnswer(EMPTY_NOTICE)
          } else {
            setAnswer(UNAVAILABLE_NOTICE)
          }
          return
        }

        if (response.outcome === "red_flag") {
          setStatus("red_flag")
          setHospitals(response.nearby_hospitals)
          return
        }

        if (response.outcome === "plan" && response.plan) {
          if (mode === "shadow") {
            setStatus("idle")
            return
          }

          const validation = validateMapPlan(response.plan, facilities, originsFlags())
          if (!validation.ok) {
            setStatus("rejected")
            setAnswer(REJECTED_NOTICE)
            return
          }

          applyPlan(validation.plan)
        }
      })
      .catch((error) => {
        if (requestId !== requestIdRef.current) {
          return
        }

        if (error instanceof DOMException && error.name === "AbortError") {
          return
        }

        setStatus("unavailable")
        setAnswer(UNAVAILABLE_NOTICE)
      })
  }, [mode, facilities, originsFlags, applyPlan])

  const undo = useCallback(() => {
    if (snapshotRef.current) {
      const snapshot = snapshotRef.current
      snapshotRef.current = null
      planRef.current = null
      setAppliedChips([])
      appliedViewRef.current = snapshot
      setView(snapshot)
      setAnswer(null) // the answer described the plan that was just reverted
      setStatus("idle")
    }
  }, [setView])

  const removeChip = useCallback((index: number) => {
    if (!snapshotRef.current || !planRef.current) {
      return
    }

    const reducedSteps = planRef.current.steps.filter((_, i) => i !== index)
    if (reducedSteps.length === 0) {
      undo()
      return
    }

    const reducedPlan: MapNavPlan = { steps: reducedSteps }
    const { next, result } = runMapPlan(snapshotRef.current, reducedPlan, facilities, effectiveOrigins())
    const answerText = renderMapAnswer(result, reducedPlan)
    setAnswer(answerText)

    if (result.end === "applied") {
      planRef.current = reducedPlan
      appliedViewRef.current = next
      setView(next)
      const chips = reducedSteps.map(chipLabel)
      setAppliedChips(chips)
      setStatus("applied")
      setAlternatives([])
    } else if (result.end === "no_match") {
      setStatus("no_match")
      setAlternatives(result.alternatives)
    } else {
      setStatus("rejected")
    }
  }, [facilities, effectiveOrigins, setView, undo])

  const runAlternative = useCallback((alt: MapAlternative) => {
    const validation = validateMapPlan(alt.plan, facilities, originsFlags())
    if (!validation.ok) {
      setStatus("rejected")
      setAnswer(REJECTED_NOTICE)
      return
    }
    applyPlan(validation.plan)
  }, [facilities, originsFlags, applyPlan])

  // Must run before the view effect below: it still sees the leaving chat's refs.
  useEffect(() => {
    controllerRef.current?.abort()
    requestIdRef.current++
    anchorRef.current = null
    setStatus("idle")
    setAnswer(null)
    setAlternatives([])
    setHospitals([])
    const previous = prevSessionRef.current
    prevSessionRef.current = sessionId
    if (restoreUndo && previous !== null && previous !== sessionId) {
      if (snapshotRef.current && planRef.current && appliedViewRef.current) {
        undoByChatRef.current.set(previous, {
          snapshot: snapshotRef.current, plan: planRef.current, applied: appliedViewRef.current, chips: appliedChips,
        })
      } else {
        undoByChatRef.current.delete(previous)
      }
    }
    const kept = restoreUndo ? undoByChatRef.current.get(sessionId) : undefined
    snapshotRef.current = kept?.snapshot ?? null
    planRef.current = kept?.plan ?? null
    appliedViewRef.current = kept?.applied ?? null
    setAppliedChips(kept?.chips ?? [])
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [sessionId])

  useEffect(() => {
    if (snapshotRef.current && appliedViewRef.current) {
      if (JSON.stringify(view) !== JSON.stringify(appliedViewRef.current)) {
        snapshotRef.current = null
        planRef.current = null
        setAppliedChips([])
        setAnswer(null) // a manual edit discards the plan, so its answer no longer applies
      }
    }
  }, [view])

  useEffect(() => {
    return () => {
      if (controllerRef.current) {
        controllerRef.current.abort()
      }
    }
  }, [])

  return {
    submit,
    status,
    answer,
    alternatives,
    hospitals,
    undo,
    canUndo: appliedChips.length > 0, // chips and snapshot are set and cleared together
    appliedChips,
    removeChip,
    runAlternative,
  }
}
