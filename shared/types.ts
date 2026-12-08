// ── Chat ────────────────────────────────────────────────────────────────────

export interface Message {
  id:         string
  session_id: string
  user_id:    string
  role:       "user" | "assistant"
  content:    string
  created_at: string
}

export interface Session {
  id:         string
  user_id:    string
  title:      string
  created_at: string
  updated_at: string
}

export interface ConversationsCache {
  sessions: Session[]
  messages: Record<string, Message[]>
}

// ── Triage ───────────────────────────────────────────────────────────────────

export type Severity         = "routine" | "moderate" | "urgent" | "emergent";
export type FacilityCategory = "hospital" | "ambulatory" | "residential";

export interface Facility {
  name:                 string;
  category:             FacilityCategory;
  source_facility_type: string;
  accepted_severity:    Severity[];
  address:              string;
  lat:                  number;
  lng:                  number;
  id?:                  string;
  source?:              string;
  created_at?:          string;
  updated_at?:          string;
  phone?:               string | null;
  business_status?:     string | null;
  weekday_hours?:       string[] | null;
  wait_minutes?:        number | null;
  raw_wait?:            string | null;
  predicted?:           boolean;
}

// ── Proximity ─────────────────────────────────────────────────────────────────

export type AnchorSource = 'gps' | 'manual_pin' | 'default'

export interface UserAnchor {
  lat:    number
  lng:    number
  source: AnchorSource
}

export interface NearbyFacility {
  facility_id:     string
  facility_name:   string
  category:        string
  address:         string
  phone:           string | null
  is_operational:  boolean
  distance_m:      number
  eta_walk_min:    number
  eta_transit_min: number
  eta_drive_min:   number
  wait_minutes:    number | null
}

// Body of POST /facilities/nearby. The point travels in the body, never in a URL or access log.
export interface NearbyRequest {
  lat:               number
  lng:               number
  radius_m?:         number   // default 5000, capped at 50000
  category?:         FacilityCategory
  max_wait_minutes?: number
}

export interface TriageRequest {
  message: string;
  lat:     number;
  lng:     number;
}

export interface ToolTrace {
  tool:        string;
  status:      "pending" | "done" | "error";
  durationMs?: number;
}

export interface FacilityCandidate {
  id:          string
  name:        string
  category:    FacilityCategory
  address:     string
  lat:         number
  lng:         number
  distanceKm:  number
}

export interface TriageResult {
  severity:             Severity
  reasoning:            string
  recommended_facility: FacilityCandidate | null
  nearby_facilities:    FacilityCandidate[]
}

// Active slot types matching the backend table.
export type SlotType = 'pain_band' | 'duration' | 'onset'

export interface AnswerOption {
  id:    string
  label: string
  text:  string
}

export interface AnswerQuestion {
  slot_type: SlotType
  options:   AnswerOption[]
}

export interface TappedAnswer {
  slot_type: SlotType
  option_id: string
}

export interface SummaryEvidence {
  quote:       string
  source:      string
  source_url:  string | null
  source_note: string | null
  claim:       string
  element_id:  string
}

export interface SituationSummary {
  kind:     'verified' | 'fallback'
  severity: Severity
  evidence: SummaryEvidence[]
  closing:  string
}

export interface ChatMessageResponse {
  user_message:      Message
  assistant_message: Message
  triage:            TriageResult | null
  question:          AnswerQuestion | null
  summary:           SituationSummary | null
  sufficiency?:      SufficiencyDebug | null
}

export interface SufficiencyDebug {
  covered: boolean
  missing: string[]
  asking: string | null
  replaced_question: boolean
}

// ── Profile ────────────────────────────────────────────────────────────────

export interface Profile {
  id:                       string
  user_id:                  string
  getting_started_done:     boolean
  location_preference:      'always' | 'ask'
  push_enabled:              boolean
  emergency_contact_name:   string | null
  emergency_contact_phone:  string | null
  auto_alert_opt_in:        boolean
  allergies:                string | null
  conditions:               string | null
  blood_type:               string | null
  medical_chat_opt_in:      boolean
}

// ── Notifications ─────────────────────────────────────────────────────────────

export interface SendNotificationRequest {
  player_id: string
  title: string
  body: string
}

export interface SendNotificationResponse {
  notification_id: string | null
}

export interface NotificationDevice {
  subscription_id: string
  device_type:     string
  active:          boolean
}

export interface ListDevicesResponse {
  devices: NotificationDevice[]
}

// ── Triage UI ─────────────────────────────────────────────────────────────────

export interface RouteResult {
  facilityId:  string
  etaMinutes:  number
  distanceKm:  number
  geometry:    [number, number][] | null
  estimated?:  boolean
}

export interface TriageUIState {
  active:                boolean
  sessionId:             string | null
  severity:              Severity | null
  reasoning:             string | null
  recommendedFacility:   FacilityCandidate | null
  nearbyFacilities:      FacilityCandidate[]
  userCoords:            { lat: number; lng: number } | null
  routes:                RouteResult[]
  recommendedFacilityId: string | null
  roadGeometry:          [number, number][] | null
  travelMode:            TravelModeKey
  routeLoading:          boolean
}

// ── Guest demo ────────────────────────────────────────────────────────────────

export type TravelModeKey = "car" | "bike" | "bus" | "walk"

export interface AppConfig {
  demo_mode:         boolean
  starter_prompts:   string[]
  downtown_fallback: { lat: number; lng: number }
  modes_enabled:     TravelModeKey[]
  routes_up_front?:  number
  lookup_enabled:    boolean
  map_nav_mode:      MapNavMode
  chat_restore_mode: ChatRestoreMode
}

export interface GeocodeRequest {
  text: string
}

export interface GeocodeResult {
  lat:   number
  lng:   number
  label: string
}

export type GeocodeErrorCode = "not_found" | "busy" | "daily_cap" | "disabled" | "unavailable"

export interface GeocodeError {
  code:         GeocodeErrorCode
  retry_after?: number
}

export type Thumb = "up" | "down"

export interface FeedbackRequest {
  session_id: string
  message_id: string
  thumb:      Thumb
  comment?:   string | null
}

export interface GuestEventRequest {
  type:         "route_drawn" | "mode_changed" | "summary_link_tapped" | "lookup_shown" | "directions_tapped" | "call_911_tapped" // client-postable measurement event type
  session_id?:  string          // required for route_drawn, mode_changed, summary_link_tapped; optional for directions_tapped, call_911_tapped; forbidden for lookup_shown
  mode?:        TravelModeKey   // required for mode_changed; optional for route_drawn; forbidden for all others
  duration_ms?: number          // required for lookup_shown; optional for mode_changed (0..120000); forbidden for all others
  element_id?:  string          // required for summary_link_tapped (3 digits with an optional dot suffix); forbidden for all others
}

export interface RoutesRequest {
  origin:       { lat: number; lng: number }
  facility_ids: string[]        // 1 to 3, unique
  mode:         TravelModeKey
  severity?:    Severity
}

export interface CandidateRoute {
  facility_id: string
  eta_minutes: number | null             // null when this candidate has no route
  distance_km: number | null
  geometry:    [number, number][] | null // [lat, lng] pairs
  estimated?:  boolean
}

export interface RoutesResponse {
  mode:                TravelModeKey
  routes:              CandidateRoute[]  // same order as facility_ids
  fastest_facility_id: string | null
}

export interface BusyResponse {
  code:        "busy"
  retry_after: number
}

// GET /internal/memory-profile — staging only (MEMORY_PROFILE), X-Internal token required
export interface MemoryProfileSite {
  site:            string   // "path/file.py:line"
  size_diff_bytes: number   // growth since the baseline taken at startup
  count_diff:      number
}

export interface MemoryProfileResponse {
  traced_bytes: number      // live tracemalloc total
  rss_bytes:    number      // resident set size of the process
  top:          MemoryProfileSite[]  // largest growth first, at most 20
}

// ── Map Navigation ────────────────────────────────────────────────────────────

export type MapNavMode        = "off" | "shadow" | "enforce"
export type ChatRestoreMode   = "off" | "enforce"
export type MapCategoryFilter = "all" | FacilityCategory
export type HoursFilterKey    = "open_now" | "open_24h" | "open_weekends"
export type MapCenterTarget   = "user" | "anchor" | "downtown" | "fit_results"
export type MapOrigin         = "user" | "anchor"
export type ResultRef         = "first_result" | "all_results"

export const MAX_RADIUS_KM  = 50
export const MAX_PLAN_STEPS = 5

export type MapNavStep =
  | { action: "set_category";      category: MapCategoryFilter }
  | { action: "set_hours";         filter: HoursFilterKey; enabled: boolean }
  | { action: "set_proximity";     radius_km: number | null }
  | { action: "clear_filters" }
  | { action: "focus_facility";    target: string | ResultRef }
  | { action: "emphasize";         targets: string[] | ResultRef }
  | { action: "center_view";       target: MapCenterTarget }
  // Plan-step view of the shared search tool.
  | { action: "search_facilities"; category: MapCategoryFilter; open_now: boolean;
      origin: MapOrigin; radius_km: number; sort: "distance"; limit: number }

export interface MapNavPlan { steps: MapNavStep[] }

export interface MapNavRequest {
  query:   string
  anchor?: { lat: number; lng: number } | null
  has_user_coords?: boolean // default false: the server never plans from "user" without GPS
}

export type MapNavOutcome = "plan" | "red_flag" | "empty" | "unavailable"

export type MapNavReason = "unsupported_place" | "kind_not_in_data"

export interface MapNavResponse {
  outcome:          MapNavOutcome
  plan:             MapNavPlan | null
  nearby_hospitals: FacilityCandidate[]
  reason?:          MapNavReason | null // set only when outcome is "empty" and the code, not the model, decided
}

export type MapRunEnd = "applied" | "no_match" | "rejected"

export interface MapAlternative {
  label: string
  plan:  MapNavPlan
}

export interface MapViewState {
  categoryFilter:     MapCategoryFilter
  openNow:            boolean
  open24h:            boolean
  openWeekends:       boolean
  waitTime:           string
  radius_km:          number | null
  highlightedIds:     string[]
  nearestMode:        boolean
  nearestLimit:       number
  manualPin:          { lat: number; lng: number } | null
  selectedFacilityId: string | null
  center:             [number, number] | null
  zoom:               number | null
  highlightRequest?:  { id: string; requestId: number } | null
}

export type MapViewSnapshot = MapViewState

export interface ChatSessionState {
  triage:          TriageUIState
  mapView:         MapViewState
  undoSnapshot:    MapViewSnapshot | null
  summaries:       Record<string, SituationSummary>
  pendingQuestion: { question: AnswerQuestion; messageId: string; label: string } | null
}

// Shared tools (path B)
export interface ToolLatLng { lat: number; lng: number }
export type VerificationStatus = "verified" | "unverified"
export type UnverifiedReason   = "missing_contact_and_hours"
export type TravelTimeStatus   = "confirmed" | "estimated" | "unknown"
export type TravelTimeSource   = "geoapify_live" | "recorded" | "haversine_fallback" | "unavailable"
export type TravelTimeReason   = "ok" | "rate_limited" | "provider_error" | "provider_timeout" | "no_route"
  | "missing_coords" | "mode_unverified" | "no_transit_step" | "not_configured" | "cap_exceeded" | "deadline_exceeded"
export interface SearchFacilitiesInput { origin: ToolLatLng; category: MapCategoryFilter; radius_km: number; max_wait_minutes: number | null; sort: "distance"; limit: number }
export interface FacilitySearchHit { facility_id: string; name: string; category: FacilityCategory; address: string; phone: string | null; distance_km: number; wait_minutes: number | null; verification_status: VerificationStatus }
export interface SearchFacilitiesOutput { facilities: FacilitySearchHit[]; total_matched: number; truncated: boolean }
export interface FacilityDetailsInput { facility_ids: string[] }
export interface FacilityDetail extends Omit<FacilitySearchHit, "distance_km"> { lat: number; lng: number; weekday_hours: string[]; open_now: boolean | null; unverified_reason: UnverifiedReason | null }
export interface FacilityDetailsOutput { facilities: FacilityDetail[]; not_found_ids: string[] }
export interface TravelTimesInput { origin: ToolLatLng; facility_ids: string[]; mode: TravelModeKey; allow_estimate_fallback: boolean }
export interface TravelTimeResult { facility_id: string; minutes: number | null; status: TravelTimeStatus; source: TravelTimeSource; reason: TravelTimeReason; attempts: number }
export interface TravelTimesOutput { mode: TravelModeKey; results: TravelTimeResult[]; degraded: boolean }
// estimated must always be shown as "about N min (estimate)", never as a routed time; minutes is null exactly when status is unknown
