from typing import Annotated, Literal, Union
import unicodedata
from enum import Enum
from uuid import UUID
from datetime import datetime
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

class Severity(str, Enum):
    routine  = "routine"
    moderate = "moderate"
    urgent   = "urgent"
    emergent = "emergent"


class FacilityCategory(str, Enum):
    hospital    = "hospital"
    ambulatory  = "ambulatory"
    residential = "residential"


class Facility(BaseModel):
    name:                 str
    category:             FacilityCategory
    source_facility_type: str
    accepted_severity:    list[Severity]
    address:              str
    lat:                  float
    lng:                  float
    id:                   UUID | None = None
    source:               str | None = None
    created_at:           datetime | None = None
    updated_at:           datetime | None = None
    phone:                str | None = None
    business_status:      str | None = None
    weekday_hours:        list[str] | None = None
    wait_minutes:         int | None = None
    raw_wait:             str | None = None
    predicted:            bool = False


class SessionBase(BaseModel):
    id:         UUID
    user_id:    UUID
    title:      str
    created_at: datetime
    updated_at: datetime


class MessageBase(BaseModel):
    id:         UUID
    session_id: UUID
    user_id:    UUID
    role:       str
    content:    str
    created_at: datetime


SlotType = Literal["pain_band", "duration", "onset"]


class AnswerOption(BaseModel):
    id:    str
    label: str
    text:  str


class AnswerQuestion(BaseModel):
    slot_type: SlotType
    options:   list[AnswerOption]


class TappedAnswer(BaseModel):
    slot_type: SlotType
    option_id: str


class SendMessageRequest(BaseModel):
    session_id: UUID
    content:    str = Field(..., min_length=1, max_length=4000)
    lat:        float | None = None
    lng:        float | None = None
    answer:     TappedAnswer | None = None


class FacilityCandidate(BaseModel):
    id:          str
    name:        str
    category:    FacilityCategory
    address:     str
    lat:         float
    lng:         float
    distanceKm:  float


class TriageResult(BaseModel):
    severity:             Severity
    reasoning:            str
    recommended_facility: FacilityCandidate | None = None
    nearby_facilities:    list[FacilityCandidate] = []


class SummaryEvidence(BaseModel):
    quote:       str
    source:      str
    source_url:  str | None = None
    source_note: str | None = None
    claim:       str
    element_id:  str


class SituationSummary(BaseModel):
    kind:     Literal["verified", "fallback"]
    severity: Severity
    evidence: list[SummaryEvidence]
    closing:  str


class CreateSessionRequest(BaseModel):
    first_message: str = Field(..., min_length=1, max_length=4000)


class SessionWithMessages(BaseModel):
    session:  SessionBase
    messages: list[MessageBase]


class PastConversationsResponse(BaseModel):
    sessions: list[SessionWithMessages]
    etag:     str


class NearbyFacilityResult(BaseModel):
    facility_id:     str
    facility_name:   str
    category:        str
    address:         str
    phone:           str | None
    is_operational:  bool
    distance_m:      int
    eta_walk_min:    int
    eta_transit_min: int
    eta_drive_min:   int
    wait_minutes:    int | None = None


class NearbyRequest(BaseModel):
    """Body of POST /facilities/nearby (the GET keeps query params for older clients)."""
    model_config = ConfigDict(extra="forbid")

    lat:              float = Field(ge=-90, le=90)
    lng:              float = Field(ge=-180, le=180)
    radius_m:         int = Field(default=5000, ge=1)
    category:         Literal["hospital", "ambulatory", "residential"] | None = None
    max_wait_minutes: int | None = Field(default=None, ge=0)


class Profile(BaseModel):
    id:                      UUID
    user_id:                 UUID
    getting_started_done:    bool
    location_preference:     str
    push_enabled:             bool
    emergency_contact_name:  str | None = None
    emergency_contact_phone: str | None = None
    auto_alert_opt_in:       bool
    allergies:               str | None = None
    conditions:              str | None = None
    blood_type:              str | None = None
    medical_chat_opt_in:     bool


TravelMode = Literal["car", "bike", "bus", "walk"]

class LatLng(BaseModel):
    lat: float
    lng: float


class AppConfig(BaseModel):
    demo_mode:         bool
    starter_prompts:   list[str]
    downtown_fallback: LatLng
    modes_enabled:     list[Literal["car", "bike", "bus", "walk"]]
    routes_up_front:   int = 1
    lookup_enabled:    bool = False
    map_nav_mode:      Literal["off", "shadow", "enforce"] = "off"
    chat_restore_mode: Literal["off", "enforce"] = "off"


class GeocodeRequest(BaseModel):
    text: str = Field(min_length=1, max_length=120)

    @field_validator("text")
    @classmethod
    def _clean(cls, value: str) -> str:
        value = value.strip()
        if not value or any(unicodedata.category(c) == "Cc" for c in value):
            raise ValueError("text must be non-empty and free of control characters")
        return value


class GeocodeResult(BaseModel):
    lat:   float
    lng:   float
    label: str


class FeedbackRequest(BaseModel):
    session_id: UUID
    message_id: UUID
    thumb:      Literal["up", "down"]
    comment:    str | None = Field(default=None, max_length=2000)


class GuestEventRequest(BaseModel):
    type: Literal[
        "route_drawn",
        "mode_changed",
        "summary_link_tapped",
        "lookup_shown",
        "directions_tapped",
        "call_911_tapped",
    ]
    session_id:  UUID | None = None
    mode:        TravelMode | None = None
    duration_ms: int | None = Field(default=None, ge=0, le=120000)
    element_id:  str | None = Field(default=None, pattern=r"^[0-9]{3}(\.[0-9]+)?$")

    @model_validator(mode="after")
    def _fields_match_the_type(self) -> "GuestEventRequest":
        self._check_session_and_duration()
        if self.type == "mode_changed" and self.mode is None:
            raise ValueError("mode is required for mode_changed")
        if self.type not in ("route_drawn", "mode_changed") and self.mode is not None:
            raise ValueError(f"mode is not allowed for {self.type}")
        if self.type == "summary_link_tapped" and self.element_id is None:
            raise ValueError("element_id is required for summary_link_tapped")
        if self.type != "summary_link_tapped" and self.element_id is not None:
            raise ValueError("element_id is only allowed for summary_link_tapped")
        return self

    def _check_session_and_duration(self) -> None:
        if self.type == "lookup_shown" and self.session_id is not None:
            raise ValueError("session_id is not allowed for lookup_shown")
        if self.type in ("route_drawn", "mode_changed", "summary_link_tapped") and self.session_id is None:
            raise ValueError(f"session_id is required for {self.type}")
        if self.type == "lookup_shown" and self.duration_ms is None:
            raise ValueError("duration_ms is required for lookup_shown")
        if self.type not in ("mode_changed", "lookup_shown") and self.duration_ms is not None:
            raise ValueError("duration_ms is only allowed for mode_changed and lookup_shown")


class RoutesRequest(BaseModel):
    origin:       LatLng
    facility_ids: list[str] = Field(..., min_length=1, max_length=3)
    mode:         TravelMode
    severity:     Severity | None = None

    @field_validator("origin")
    @classmethod
    def _origin_in_range(cls, origin: LatLng) -> LatLng:
        if not (-90 <= origin.lat <= 90 and -180 <= origin.lng <= 180):
            raise ValueError("origin is out of range")
        return origin

    @field_validator("facility_ids")
    @classmethod
    def _ids_are_unique(cls, ids: list[str]) -> list[str]:
        if len(set(ids)) != len(ids):
            raise ValueError("facility_ids must be unique")
        return ids


class CandidateRoute(BaseModel):
    facility_id: str
    eta_minutes: int | None = None
    distance_km: float | None = None
    geometry:    list[tuple[float, float]] | None = None
    estimated:   bool = False


class RoutesResponse(BaseModel):
    mode:                TravelMode
    routes:              list[CandidateRoute]
    fastest_facility_id: str | None = None


class MemoryProfileSite(BaseModel):
    site:            str
    size_diff_bytes: int
    count_diff:      int


class MemoryProfileResponse(BaseModel):
    traced_bytes: int
    rss_bytes:    int
    top:          list[MemoryProfileSite]


# ── Map Navigation ────────────────────────────────────────────────────────────

MapNavMode = Literal["off", "shadow", "enforce"]
ChatRestoreMode = Literal["off", "enforce"]
MapCategoryFilter = Literal["all", "hospital", "ambulatory", "residential"]
HoursFilterKey = Literal["open_now", "open_24h", "open_weekends"]
MapCenterTarget = Literal["user", "anchor", "downtown", "fit_results"]
MapOrigin = Literal["user", "anchor"]
ResultRef = Literal["first_result", "all_results"]

MAX_RADIUS_KM: int = 50
MAX_PLAN_STEPS: int = 5


class SetCategoryStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action:   Literal["set_category"]
    category: MapCategoryFilter


class SetHoursStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action:  Literal["set_hours"]
    filter:  HoursFilterKey
    enabled: bool


class SetProximityStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action:    Literal["set_proximity"]
    radius_km: int | None

    @field_validator("radius_km", mode="before")
    @classmethod
    def _reject_bool_radius(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("radius_km must not be a boolean")
        return value

    @field_validator("radius_km")
    @classmethod
    def _radius_in_range(cls, value: int | None) -> int | None:
        if value is not None and not (1 <= value <= MAX_RADIUS_KM):
            raise ValueError(f"radius_km must be between 1 and {MAX_RADIUS_KM}")
        return value


class ClearFiltersStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["clear_filters"]


class FocusFacilityStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["focus_facility"]
    target: str = Field(min_length=1)


class EmphasizeStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action:  Literal["emphasize"]
    targets: list[str] | Literal["all_results"]

    @field_validator("targets")
    @classmethod
    def _validate_targets(
        cls, value: list[str] | Literal["all_results"]
    ) -> list[str] | Literal["all_results"]:
        if isinstance(value, list):
            if not (1 <= len(value) <= 10):
                raise ValueError("targets must contain 1 to 10 items")
            if any(not item for item in value):
                raise ValueError("targets items must be non-empty")
        return value


class CenterViewStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action: Literal["center_view"]
    target: MapCenterTarget


class SearchFacilitiesStep(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    action:    Literal["search_facilities"]
    category:  MapCategoryFilter
    open_now:  bool
    origin:    MapOrigin
    radius_km: int
    sort:      Literal["distance"]
    limit:     int

    @field_validator("radius_km", "limit", mode="before")
    @classmethod
    def _reject_bool_ints(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("boolean is not allowed for integer fields")
        return value

    @field_validator("radius_km")
    @classmethod
    def _radius_in_range(cls, value: int) -> int:
        if not (1 <= value <= MAX_RADIUS_KM):
            raise ValueError(f"radius_km must be between 1 and {MAX_RADIUS_KM}")
        return value

    @field_validator("limit")
    @classmethod
    def _limit_in_range(cls, value: int) -> int:
        if not (1 <= value <= 10):
            raise ValueError("limit must be between 1 and 10")
        return value


MapNavStep = Annotated[
    Union[
        SetCategoryStep,
        SetHoursStep,
        SetProximityStep,
        ClearFiltersStep,
        FocusFacilityStep,
        EmphasizeStep,
        CenterViewStep,
        SearchFacilitiesStep,
    ],
    Field(discriminator="action"),
]


class MapNavPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    steps: list[MapNavStep] = Field(min_length=1, max_length=MAX_PLAN_STEPS)


class MapNavRequest(BaseModel):
    query:  str = Field(min_length=1, max_length=500)
    anchor: LatLng | None = None
    has_user_coords: bool = False  # safe default: no GPS unless the client says so

    @field_validator("anchor")
    @classmethod
    def _anchor_in_range(cls, anchor: LatLng | None) -> LatLng | None:
        if anchor is not None and not (-90 <= anchor.lat <= 90 and -180 <= anchor.lng <= 180):
            raise ValueError("anchor is out of range")
        return anchor


MapNavOutcome = Literal["plan", "red_flag", "empty", "unavailable"]
MapNavReason = Literal["unsupported_place", "kind_not_in_data"]


class MapNavResponse(BaseModel):
    outcome:          MapNavOutcome
    plan:             MapNavPlan | None = None
    nearby_hospitals: list[FacilityCandidate] = Field(default_factory=list)
    # Set only on "empty" when the code, not the model, decided (before any model call).
    reason:           MapNavReason | None = None

    @model_validator(mode="after")
    def _reason_only_with_empty(self) -> "MapNavResponse":
        if self.reason is not None and self.outcome != "empty":
            raise ValueError("reason is only allowed when outcome is 'empty'")
        return self


# ──────────────────────────────────────────────────────────────────────
# Shared tool contracts (appended)
# ──────────────────────────────────────────────────────────────────────
VerificationStatus = Literal["verified", "unverified"]
UnverifiedReason   = Literal["missing_contact_and_hours"]
TravelTimeStatus   = Literal["confirmed", "estimated", "unknown"]
TravelTimeSource   = Literal["geoapify_live", "recorded", "haversine_fallback", "unavailable"]
TravelTimeReason   = Literal["ok", "rate_limited", "provider_error", "provider_timeout", "no_route",
                             "missing_coords", "mode_unverified", "not_configured", "cap_exceeded", "deadline_exceeded"]
MapCategoryFilter  = Literal["all", "hospital", "ambulatory", "residential"]


class ToolLatLng(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)


class SearchFacilitiesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: ToolLatLng
    category: MapCategoryFilter = "all"
    radius_km: int = Field(default=10, ge=1, le=50)
    max_wait_minutes: int | None = Field(default=None, ge=0)
    sort: Literal["distance"] = "distance"
    limit: int = Field(default=10, ge=1, le=50)


class FacilitySearchHit(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: str
    name: str
    category: FacilityCategory
    address: str
    phone: str | None
    distance_km: float
    wait_minutes: int | None
    verification_status: VerificationStatus


class SearchFacilitiesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facilities: list[FacilitySearchHit]
    total_matched: int
    truncated: bool


class FacilityDetailsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_ids: list[str]

    @model_validator(mode="after")
    def _ids_must_be_unique_and_bounded(self) -> "FacilityDetailsInput":
        if len(self.facility_ids) < 1 or len(self.facility_ids) > 10:
            raise ValueError("facility_ids must contain 1 to 10 items")
        if len(set(self.facility_ids)) != len(self.facility_ids):
            raise ValueError("facility_ids must be unique")
        return self


class FacilityDetail(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: str
    name: str
    category: FacilityCategory
    address: str
    phone: str | None
    distance_km: float
    wait_minutes: int | None
    verification_status: VerificationStatus
    lat: float
    lng: float
    weekday_hours: list[str]
    open_now: bool | None = None
    unverified_reason: UnverifiedReason | None = None


class FacilityDetailsOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facilities: list[FacilityDetail]
    not_found_ids: list[str]


class TravelTimesInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    origin: ToolLatLng
    facility_ids: list[str]
    mode: TravelMode
    allow_estimate_fallback: bool = True

    @model_validator(mode="after")
    def _ids_must_be_unique_and_bounded(self) -> "TravelTimesInput":
        if not (1 <= len(self.facility_ids) <= 5):
            raise ValueError("facility_ids must contain 1 to 5 items")
        if len(set(self.facility_ids)) != len(self.facility_ids):
            raise ValueError("facility_ids must be unique")
        return self


class TravelTimeResult(BaseModel):
    model_config = ConfigDict(extra="forbid")
    facility_id: str
    minutes: int | None
    status: TravelTimeStatus
    source: TravelTimeSource
    reason: TravelTimeReason
    attempts: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def _status_minutes_consistency(self) -> "TravelTimeResult":
        if self.status == "unknown" and self.minutes is not None:
            raise ValueError("status 'unknown' requires minutes to be None")
        if self.status != "unknown" and self.minutes is None:
            raise ValueError(f"status '{self.status}' requires minutes to be an integer")
        return self


class TravelTimesOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: TravelMode
    results: list[TravelTimeResult]
    degraded: bool
