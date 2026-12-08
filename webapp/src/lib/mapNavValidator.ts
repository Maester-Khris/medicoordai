import { MAX_PLAN_STEPS, MAX_RADIUS_KM } from "@shared/types"
import type { Facility, MapNavPlan, MapNavStep } from "@shared/types"

export type ValidationFailureReason =
  | "invalid_shape"
  | "empty_plan"
  | "too_many_steps"
  | "unknown_action"
  | "extra_fields"
  | "invalid_enum"
  | "out_of_range"
  | "missing_origin"
  | "unknown_facility_id"
  | "bad_reference"
  | "conflicting_steps"

export type MapPlanValidationResult =
  | { ok: true; plan: MapNavPlan }
  | { ok: false; reason: ValidationFailureReason }

type MapNavAction = MapNavStep["action"]

type OriginsState = { hasUserCoords: boolean; hasAnchor: boolean }

const ALLOWED_ACTION_LIST: readonly MapNavAction[] = [
  "set_category",
  "set_hours",
  "set_proximity",
  "clear_filters",
  "focus_facility",
  "emphasize",
  "center_view",
  "search_facilities",
]

const ALLOWED_ACTIONS: ReadonlySet<string> = new Set<string>(ALLOWED_ACTION_LIST)

const ALLOWED_KEYS: Record<MapNavAction, ReadonlySet<string>> = {
  set_category:      new Set(["action", "category"]),
  set_hours:         new Set(["action", "filter", "enabled"]),
  set_proximity:     new Set(["action", "radius_km"]),
  clear_filters:     new Set(["action"]),
  focus_facility:    new Set(["action", "target"]),
  emphasize:         new Set(["action", "targets"]),
  center_view:       new Set(["action", "target"]),
  search_facilities: new Set(["action", "category", "open_now", "origin", "radius_km", "sort", "limit"]),
}

const VALID_CATEGORIES: ReadonlySet<string>     = new Set(["all", "hospital", "ambulatory", "residential"])
const VALID_HOURS_FILTERS: ReadonlySet<string>  = new Set(["open_now", "open_24h", "open_weekends"])
const VALID_ORIGINS: ReadonlySet<string>        = new Set(["user", "anchor"])
const VALID_CENTER_TARGETS: ReadonlySet<string> = new Set(["user", "anchor", "downtown", "fit_results"])
const FILTER_ACTIONS: ReadonlySet<MapNavAction> = new Set<MapNavAction>(["set_category", "set_hours", "set_proximity"])
const SINGLE_VALUED_ACTIONS: ReadonlySet<MapNavAction> = new Set<MapNavAction>([
  "set_category",
  "set_proximity",
  "clear_filters",
  "focus_facility",
  "emphasize",
  "center_view",
])

const MAX_SEARCH_LIMIT = 10
const MAX_EMPHASIZE_TARGETS = 10

function isPlainObject(value: unknown): value is Record<string, unknown> {
  if (typeof value !== "object" || value === null || Array.isArray(value)) {
    return false
  }
  const proto: unknown = Object.getPrototypeOf(value)
  return proto === Object.prototype || proto === null
}

function isResultRef(value: unknown): value is "first_result" | "all_results" {
  return value === "first_result" || value === "all_results"
}

function isBoundedInteger(value: unknown, min: number, max: number): boolean {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max
}

// Rule 1: Reject malformed top-level payloads before inspecting any step.
// Plans come from model-controlled output near the 911 path, so only `{ steps: object[] }` is accepted.
function extractStepObjects(plan: unknown): Record<string, unknown>[] | null {
  if (!isPlainObject(plan)) return null
  const keys = Object.keys(plan)
  if (keys.length !== 1 || keys[0] !== "steps") return null
  const rawSteps = plan.steps
  if (!Array.isArray(rawSteps)) return null

  const steps: Record<string, unknown>[] = []
  for (let i = 0; i < rawSteps.length; i++) {
    const item: unknown = rawSteps[i]
    if (!isPlainObject(item)) return null
    steps.push(item)
  }
  return steps
}

// Rule 2: Empty plans are rejected so callers never treat a no-op as an applied navigation.
function checkNonEmpty(steps: readonly Record<string, unknown>[]): ValidationFailureReason | null {
  return steps.length >= 1 ? null : "empty_plan"
}

// Rule 3: Bound total steps to prevent oversized or runaway model plans.
function checkMaxSteps(steps: readonly Record<string, unknown>[]): ValidationFailureReason | null {
  return steps.length <= MAX_PLAN_STEPS ? null : "too_many_steps"
}

// Rule 4: Enforce the closed action vocabulary so untrusted plans cannot invoke arbitrary UI verbs.
function checkKnownActions(steps: readonly Record<string, unknown>[]): MapNavAction[] | null {
  const actions: MapNavAction[] = []
  for (const step of steps) {
    if (typeof step.action !== "string" || !ALLOWED_ACTIONS.has(step.action)) {
      return null
    }
    actions.push(step.action as MapNavAction)
  }
  return actions
}

// Rule 5: Reject extra fields (such as injected lat/lng, URLs, or arbitrary text) and missing required keys.
function checkExactStepFields(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    const allowed = ALLOWED_KEYS[actions[i]]
    for (const key of Object.keys(step)) {
      if (!allowed.has(key)) return "extra_fields"
    }
    for (const requiredKey of allowed) {
      if (!Object.prototype.hasOwnProperty.call(step, requiredKey)) {
        return "invalid_shape"
      }
    }
  }
  return null
}

// Rule 6: Validate closed category and origin enums on category/search steps.
function checkCategoryAndOriginEnums(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    const action = actions[i]
    if (action === "set_category" || action === "search_facilities") {
      if (typeof step.category !== "string" || !VALID_CATEGORIES.has(step.category)) {
        return "invalid_enum"
      }
    }
    if (action === "search_facilities") {
      if (typeof step.origin !== "string" || !VALID_ORIGINS.has(step.origin)) {
        return "invalid_enum"
      }
    }
  }
  return null
}

// Rule 7: Validate hours filter key and strict boolean toggle.
function checkHoursSteps(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    if (actions[i] !== "set_hours") continue
    const step = steps[i]
    if (typeof step.filter !== "string" || !VALID_HOURS_FILTERS.has(step.filter)) {
      return "invalid_enum"
    }
    if (typeof step.enabled !== "boolean") {
      return "invalid_enum"
    }
  }
  return null
}

// Rule 8: Bound proximity and search radii to safe integer kilometer limits.
function checkRadiusRanges(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    const action = actions[i]
    if (action === "set_proximity") {
      if (step.radius_km !== null && !isBoundedInteger(step.radius_km, 1, MAX_RADIUS_KM)) {
        return "out_of_range"
      }
    } else if (action === "search_facilities") {
      if (!isBoundedInteger(step.radius_km, 1, MAX_RADIUS_KM)) {
        return "out_of_range"
      }
    }
  }
  return null
}

// Rule 9: Bound search result limit and enforce distance-only sorting (never wait-time ranking) and boolean open_now.
function checkSearchParams(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    if (actions[i] !== "search_facilities") continue
    const step = steps[i]
    if (!isBoundedInteger(step.limit, 1, MAX_SEARCH_LIMIT)) return "out_of_range"
    if (step.sort !== "distance") return "out_of_range"
    if (typeof step.open_now !== "boolean") return "out_of_range"
  }
  return null
}

// Rule 10: Prevent search_facilities from referencing an origin the client does not actually have.
function checkSearchOrigins(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
  origins: OriginsState,
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    if (actions[i] !== "search_facilities") continue
    const origin = steps[i].origin
    if (origin === "user" && !origins.hasUserCoords) return "missing_origin"
    if (origin === "anchor" && !origins.hasAnchor) return "missing_origin"
  }
  return null
}

// Rule 13: Validate center_view target enum and verify required coordinates exist.
function checkCenterViews(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
  origins: OriginsState,
): ValidationFailureReason | null {
  for (let i = 0; i < steps.length; i++) {
    if (actions[i] !== "center_view") continue
    const target = steps[i].target
    if (typeof target !== "string" || !VALID_CENTER_TARGETS.has(target)) {
      return "invalid_enum"
    }
    if (target === "user" && !origins.hasUserCoords) return "missing_origin"
    if (target === "anchor" && !origins.hasAnchor) return "missing_origin"
  }
  return null
}

// Build closed set of valid facility IDs. Facilities lacking a non-empty `id` are excluded
// because `Facility.id` is optional and cannot be targeted unambiguously.
function buildValidFacilityIds(facilities: readonly Facility[]): ReadonlySet<string> {
  const ids = new Set<string>()
  for (const facility of facilities) {
    if (typeof facility.id === "string" && facility.id.length > 0) {
      ids.add(facility.id)
    }
  }
  return ids
}

// Rule 12 & Rule 11: Validate search result references in step order and verify explicit facility IDs exist.
function checkReferencesAndFacilityIds(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
  validFacilityIds: ReadonlySet<string>,
): ValidationFailureReason | null {
  let hasSeenSearch = false
  let searchCount = 0

  for (let i = 0; i < steps.length; i++) {
    const step = steps[i]
    const action = actions[i]

    if (action === "search_facilities") {
      searchCount += 1
      if (searchCount > 1) return "bad_reference"
      hasSeenSearch = true
      continue
    }

    if (action === "focus_facility") {
      const target = step.target
      if (target === "all_results") return "bad_reference"
      if (target === "first_result") {
        if (!hasSeenSearch) return "bad_reference"
        continue
      }
      if (typeof target !== "string" || target.length === 0 || !validFacilityIds.has(target)) {
        return "unknown_facility_id"
      }
      continue
    }

    if (action === "emphasize") {
      const targets = step.targets
      if (targets === "first_result") return "bad_reference"
      if (targets === "all_results") {
        if (!hasSeenSearch) return "bad_reference"
        continue
      }
      if (!Array.isArray(targets) || targets.length < 1 || targets.length > MAX_EMPHASIZE_TARGETS) {
        return "unknown_facility_id"
      }
      for (let j = 0; j < targets.length; j++) {
        const id: unknown = targets[j]
        if (typeof id !== "string" || id.length === 0 || !validFacilityIds.has(id) || isResultRef(id)) {
          return "unknown_facility_id"
        }
      }
    }
  }

  return null
}

// Rule 14: Reject self-contradictory plans (clearing after filtering, duplicate single-valued actions, or duplicate hours keys).
function checkConflictingSteps(
  steps: readonly Record<string, unknown>[],
  actions: readonly MapNavAction[],
): ValidationFailureReason | null {
  let hasSeenFilter = false
  const seenSingleValued = new Set<MapNavAction>()
  const seenHoursFilters = new Set<string>()

  for (let i = 0; i < steps.length; i++) {
    const action = actions[i]

    if (action === "clear_filters" && hasSeenFilter) {
      return "conflicting_steps"
    }

    if (SINGLE_VALUED_ACTIONS.has(action)) {
      if (seenSingleValued.has(action)) return "conflicting_steps"
      seenSingleValued.add(action)
    }

    if (action === "set_hours") {
      const filterKey = steps[i].filter as string
      if (seenHoursFilters.has(filterKey)) return "conflicting_steps"
      seenHoursFilters.add(filterKey)
    }

    if (FILTER_ACTIONS.has(action)) {
      hasSeenFilter = true
    }
  }

  return null
}

/**
 * Atomically validates a model-produced map navigation plan against closed vocabularies,
 * bounds, available origins, and known facility IDs. Any failure rejects the entire plan
 * so partial steps can never mutate map state.
 */
export function validateMapPlan(
  plan: unknown,
  facilities: readonly Facility[],
  origins: OriginsState,
): MapPlanValidationResult {
  const steps = extractStepObjects(plan)
  if (steps === null) return { ok: false, reason: "invalid_shape" }

  const emptyErr = checkNonEmpty(steps)
  if (emptyErr !== null) return { ok: false, reason: emptyErr }

  const maxStepsErr = checkMaxSteps(steps)
  if (maxStepsErr !== null) return { ok: false, reason: maxStepsErr }

  const actions = checkKnownActions(steps)
  if (actions === null) return { ok: false, reason: "unknown_action" }

  const fieldsErr = checkExactStepFields(steps, actions)
  if (fieldsErr !== null) return { ok: false, reason: fieldsErr }

  const enumErr = checkCategoryAndOriginEnums(steps, actions)
  if (enumErr !== null) return { ok: false, reason: enumErr }

  const hoursErr = checkHoursSteps(steps, actions)
  if (hoursErr !== null) return { ok: false, reason: hoursErr }

  const radiusErr = checkRadiusRanges(steps, actions)
  if (radiusErr !== null) return { ok: false, reason: radiusErr }

  const searchParamsErr = checkSearchParams(steps, actions)
  if (searchParamsErr !== null) return { ok: false, reason: searchParamsErr }

  const searchOriginErr = checkSearchOrigins(steps, actions, origins)
  if (searchOriginErr !== null) return { ok: false, reason: searchOriginErr }

  const centerViewErr = checkCenterViews(steps, actions, origins)
  if (centerViewErr !== null) return { ok: false, reason: centerViewErr }

  const validFacilityIds = buildValidFacilityIds(facilities)
  const refAndIdErr = checkReferencesAndFacilityIds(steps, actions, validFacilityIds)
  if (refAndIdErr !== null) return { ok: false, reason: refAndIdErr }

  const conflictErr = checkConflictingSteps(steps, actions)
  if (conflictErr !== null) return { ok: false, reason: conflictErr }

  return { ok: true, plan: plan as MapNavPlan }
}
