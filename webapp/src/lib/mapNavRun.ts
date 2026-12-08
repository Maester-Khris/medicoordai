import type {
  Facility,
  MapAlternative,
  MapCategoryFilter,
  MapNavPlan,
  MapNavStep,
  MapRunEnd,
  MapViewState,
} from "@shared/types"
import { haversineKm, sortByDistance } from "./distance"
import type { LatLng } from "./distance"
import { nextHighlightRequest } from "./highlightRequest"
import type { HighlightRequest } from "./highlightRequest"
import { isOpenNow } from "../utils/hoursUtils"
import { validateMapPlan } from "./mapNavValidator"
import { formatWaitAsOf } from "./waitAsOf"

export interface MapPlanOrigins {
  user: LatLng | null
  anchor: LatLng | null
  downtown: LatLng
  anchorLabel?: string // names a stand-in anchor (the downtown fallback); defaults to "pinned location"
}

export interface MapRunResult {
  end: MapRunEnd
  results: Facility[]
  alternatives: MapAlternative[]
  nearestDistanceKm?: number | null
  originLabel?: string | null
  highlightRequest?: HighlightRequest | null
}

type SearchStep = Extract<MapNavStep, { action: "search_facilities" }>

const WIDEN_RADII_KM: readonly number[] = [10, 25, 50]

function cloneMapViewState(current: MapViewState): MapViewState {
  const cloned: MapViewState = {
    ...current,
    highlightedIds: [...current.highlightedIds],
    manualPin: current.manualPin ? { ...current.manualPin } : null,
    center: current.center ? [current.center[0], current.center[1]] : null,
  }
  if (current.highlightRequest !== undefined) {
    cloned.highlightRequest = current.highlightRequest
      ? { ...current.highlightRequest }
      : null
  }
  return cloned
}

function cloneStep(step: MapNavStep): MapNavStep {
  if (step.action === "emphasize" && Array.isArray(step.targets)) {
    return { ...step, targets: [...step.targets] }
  }
  return { ...step }
}

function matchesSearchCriteria(
  facility: Facility,
  originCoords: LatLng,
  category: MapCategoryFilter,
  openNow: boolean,
  radiusKm: number,
): boolean {
  if (category !== "all" && facility.category !== category) return false
  if (openNow && isOpenNow(facility.weekday_hours) === false) return false
  return haversineKm(originCoords, facility) <= radiusKm
}

function hasAnyMatch(
  facilities: readonly Facility[],
  originCoords: LatLng,
  category: MapCategoryFilter,
  openNow: boolean,
  radiusKm: number,
): boolean {
  return facilities.some((f) =>
    matchesSearchCriteria(f, originCoords, category, openNow, radiusKm),
  )
}

export function runMapPlan(
  current: MapViewState,
  plan: MapNavPlan,
  facilities: readonly Facility[],
  origins: MapPlanOrigins,
): { next: MapViewState; result: MapRunResult } {
  if (plan.steps.length === 0) {
    return {
      next: current,
      result: { end: "rejected", results: [], alternatives: [] },
    }
  }

  const next = cloneMapViewState(current)
  let searchResults: Facility[] = []
  let nearestDistanceKm: number | null = null
  let originLabel: string | null = null

  for (const step of plan.steps) {
    switch (step.action) {
      case "clear_filters": {
        next.categoryFilter = "all"
        next.openNow = false
        next.open24h = false
        next.openWeekends = false
        next.waitTime = "all"
        next.radius_km = null
        next.nearestMode = false
        next.highlightedIds = []
        next.selectedFacilityId = null
        next.highlightRequest = null
        break
      }

      case "set_category": {
        next.categoryFilter = step.category
        break
      }

      case "set_hours": {
        if (step.filter === "open_now") {
          next.openNow = step.enabled
        } else if (step.filter === "open_24h") {
          next.open24h = step.enabled
        } else {
          next.openWeekends = step.enabled
        }
        break
      }

      case "set_proximity": {
        next.radius_km = step.radius_km
        next.nearestMode = false // the nearest view widens its own radius; an explicit radius replaces it
        break
      }

      case "search_facilities": {
        const originCoords = step.origin === "anchor" ? origins.anchor : origins.user
        originLabel = step.origin === "anchor" ? (origins.anchorLabel ?? "pinned location") : "your location"
        if (!originCoords) {
          return {
            next: current,
            result: {
              end: "rejected",
              results: [],
              alternatives: [],
              nearestDistanceKm: null,
              originLabel,
            },
          }
        }

        const filtered = facilities.filter((f) =>
          matchesSearchCriteria(f, originCoords, step.category, step.open_now, step.radius_km),
        )
        const sorted = sortByDistance(filtered, originCoords).slice(0, step.limit)

        if (sorted.length === 0) {
          return {
            next: current,
            result: {
              end: "no_match",
              results: [],
              alternatives: buildAlternatives(plan, facilities, origins),
              nearestDistanceKm: null,
              originLabel,
            },
          }
        }

        searchResults = sorted.map((entry) => entry.item)
        // The map must show what the search covered, even when the plan has no separate set_proximity / set_hours / set_category step.
        next.radius_km = step.radius_km
        next.nearestMode = false
        if (step.open_now) next.openNow = true
        if (step.category !== "all") next.categoryFilter = step.category
        next.highlightedIds = sorted[0].item.id ? [sorted[0].item.id] : [] // the nearest result gets the marker ring
        nearestDistanceKm = sorted[0].km
        break
      }

      case "focus_facility": {
        let id: string | undefined
        if (step.target === "first_result") {
          if (searchResults.length === 0) {
            return {
              next: current,
              result: {
                end: "no_match",
                results: [],
                alternatives: buildAlternatives(plan, facilities, origins),
                nearestDistanceKm: null,
                originLabel,
              },
            }
          }
          id = searchResults[0].id
          if (typeof id !== "string" || id.length === 0) {
            return {
              next: current,
              result: {
                end: "rejected",
                results: [],
                alternatives: [],
                nearestDistanceKm: null,
                originLabel,
              },
            }
          }
        } else if (step.target === "all_results" || step.target.length === 0) {
          return {
            next: current,
            result: {
              end: "rejected",
              results: [],
              alternatives: [],
              nearestDistanceKm: null,
              originLabel,
            },
          }
        } else {
          id = step.target
        }

        next.selectedFacilityId = id
        next.highlightRequest = nextHighlightRequest(next.highlightRequest ?? null, id)
        break
      }

      case "emphasize": {
        if (step.targets === "all_results") {
          next.highlightedIds = searchResults
            .map((f) => f.id)
            .filter((id): id is string => typeof id === "string" && id.length > 0)
        } else if (Array.isArray(step.targets)) {
          next.highlightedIds = [...step.targets]
        } else {
          return {
            next: current,
            result: {
              end: "rejected",
              results: [],
              alternatives: [],
              nearestDistanceKm: null,
              originLabel,
            },
          }
        }
        break
      }

      case "center_view": {
        if (step.target === "user") {
          if (!origins.user) {
            return {
              next: current,
              result: {
                end: "rejected",
                results: [],
                alternatives: [],
                nearestDistanceKm: null,
                originLabel,
              },
            }
          }
          next.center = [origins.user.lat, origins.user.lng]
        } else if (step.target === "anchor") {
          if (!origins.anchor) {
            return {
              next: current,
              result: {
                end: "rejected",
                results: [],
                alternatives: [],
                nearestDistanceKm: null,
                originLabel,
              },
            }
          }
          next.center = [origins.anchor.lat, origins.anchor.lng]
        } else if (step.target === "downtown") {
          next.center = [origins.downtown.lat, origins.downtown.lng]
        } else if (searchResults.length > 0) {
          let minLat = searchResults[0].lat
          let maxLat = searchResults[0].lat
          let minLng = searchResults[0].lng
          let maxLng = searchResults[0].lng
          for (let i = 1; i < searchResults.length; i++) {
            const f = searchResults[i]
            if (f.lat < minLat) minLat = f.lat
            if (f.lat > maxLat) maxLat = f.lat
            if (f.lng < minLng) minLng = f.lng
            if (f.lng > maxLng) maxLng = f.lng
          }
          next.center = [(minLat + maxLat) / 2, (minLng + maxLng) / 2]
        }
        break
      }
    }
  }

  return {
    next,
    result: {
      end: "applied",
      results: searchResults,
      alternatives: [],
      nearestDistanceKm,
      originLabel,
      highlightRequest: next.highlightRequest ?? null,
    },
  }
}

export function buildAlternatives(
  plan: MapNavPlan,
  facilities: readonly Facility[],
  origins: MapPlanOrigins,
): MapAlternative[] {
  const searchStep = plan.steps.find(
    (s): s is SearchStep => s.action === "search_facilities",
  )
  if (!searchStep) return []

  const originCoords = searchStep.origin === "anchor" ? origins.anchor : origins.user
  if (!originCoords) return []

  const originsState = {
    hasUserCoords: origins.user !== null,
    hasAnchor: origins.anchor !== null,
  }
  const alternatives: MapAlternative[] = []

  const pushIfValid = (label: string, candidatePlan: MapNavPlan): void => {
    if (alternatives.length >= 3) return
    const check = validateMapPlan(candidatePlan, facilities, originsState)
    if (check.ok) {
      alternatives.push({ label, plan: check.plan })
    }
  }

  // Candidate 1 — wider radius
  const widerRadii = WIDEN_RADII_KM.filter((r) => r > searchStep.radius_km)
  for (const r of widerRadii) {
    if (hasAnyMatch(facilities, originCoords, searchStep.category, searchStep.open_now, r)) {
      const altPlan: MapNavPlan = {
        steps: plan.steps.map((step): MapNavStep => {
          if (step.action === "search_facilities") {
            return { ...step, radius_km: r }
          }
          if (step.action === "set_proximity") {
            return { ...step, radius_km: r }
          }
          return cloneStep(step)
        }),
      }
      pushIfValid(`Widen to ${r} km`, altPlan)
      break
    }
  }

  // Candidate 2 — hospitals
  if (searchStep.category !== "hospital") {
    const hospitalRadii = Array.from(
      new Set([searchStep.radius_km, ...WIDEN_RADII_KM]),
    ).sort((a, b) => a - b)

    for (const r of hospitalRadii) {
      if (hasAnyMatch(facilities, originCoords, "hospital", false, r)) {
        const altPlan: MapNavPlan = {
          steps: plan.steps.map((step): MapNavStep => {
            if (step.action === "search_facilities") {
              return { ...step, category: "hospital", open_now: false, radius_km: r }
            }
            if (step.action === "set_category") {
              return { ...step, category: "hospital" }
            }
            if (step.action === "set_proximity") {
              return { ...step, radius_km: r }
            }
            if (step.action === "set_hours" && step.filter === "open_now") {
              return { ...step, enabled: false }
            }
            return cloneStep(step)
          }),
        }
        pushIfValid("Show hospitals instead", altPlan)
        break
      }
    }
  }

  // Candidate 3 — relaxed hours
  if (searchStep.open_now && alternatives.length < 3) {
    if (
      hasAnyMatch(facilities, originCoords, searchStep.category, false, searchStep.radius_km)
    ) {
      const altPlan: MapNavPlan = {
        steps: plan.steps.map((step): MapNavStep => {
          if (step.action === "search_facilities") {
            return { ...step, open_now: false }
          }
          if (step.action === "set_hours" && step.filter === "open_now") {
            return { ...step, enabled: false }
          }
          return cloneStep(step)
        }),
      }
      pushIfValid("Include closed or unknown hours", altPlan)
    }
  }

  return alternatives.slice(0, 3)
}

export function renderMapAnswer(
  result: MapRunResult,
  plan: MapNavPlan,
  opts?: { waitAsOf?: string | null },
): string {
  void plan

  if (result.end === "rejected") {
    return "Could not update the map from that request."
  }

  const originText = result.originLabel ? ` near ${result.originLabel}` : ""

  if (result.end === "no_match") {
    return `No matching facilities were found${originText}. Try one of the options below.`
  }

  if (result.results.length === 0) {
    return "Map view and filters updated."
  }

  const nearest = result.results[0]
  const distText =
    typeof result.nearestDistanceKm === "number"
      ? ` (${result.nearestDistanceKm.toFixed(1)} km)`
      : ""

  let hoursText = "Hours: unknown"
  if (nearest.weekday_hours && nearest.weekday_hours.length > 0) {
    const openState = isOpenNow(nearest.weekday_hours)
    if (openState === true) {
      hoursText = "Hours: open now"
    } else if (openState === false) {
      hoursText = "Hours: closed now"
    } else {
      hoursText = "Hours: listed"
    }
  }

  const asOf = formatWaitAsOf(opts?.waitAsOf ?? null)
  const hasWaitMinutes =
    typeof nearest.wait_minutes === "number" && Number.isFinite(nearest.wait_minutes)
  const hasSource = typeof nearest.source === "string" && nearest.source.trim().length > 0
  const waitText =
    hasWaitMinutes && asOf !== null && hasSource
      ? `Wait: ~${nearest.wait_minutes} min (${asOf}, ${nearest.source})`
      : "Wait: unknown"

  return `Nearest facility${originText}: ${nearest.name}${distText} — ${hoursText}; ${waitText}.`
}
