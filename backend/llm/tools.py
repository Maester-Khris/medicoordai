from services.slots import ACTIVE_SLOT_TYPES
from services.triage_state import CHECKLIST_IDS

from .base import ToolDefinition

TRIAGE_RESPONSE = ToolDefinition(
    name="triage_response",
    description=(
        "Call this when you have sufficient information to classify the patient's "
        "symptom severity. Do NOT include a patient-facing response — "
        "the conversational response is generated separately after the nearest "
        "facility is identified from the system's data. "
        "Never invent or guess facility names."
    ),
    parameters={
        "severity": {
            "type": "string",
            "enum": ["routine", "moderate", "urgent", "emergent"],
            "description": "Symptom severity classification",
        },
        "reasoning": {
            "type": "string",
            "description": (
                "Brief clinical reasoning for the classification — "
                "1-2 sentences, internal use only, not shown to the patient"
            ),
        },
        "information_sufficient": {
            "type": "boolean",
            "description": (
                "True if all four sufficiency criteria are met "
                "(nature, duration, severity, associated symptoms). "
                "False if triage is being called due to max turn limit."
            ),
        },
    },
    required=["severity", "reasoning", "information_sufficient"],
)

REPORT_FACTS = ToolDefinition(
    name="report_facts",
    description="Internal bookkeeping, never shown to the patient. Call every turn with the facts given so far.",
    parameters={
        "complaint_code": {"type": "string", "description": 'Best-matching complaint code from the codes given, or "".'},
        "facts": {
            "type": "array",
            "description": "Checklist items the patient has answered or declined.",
            "items": {
                "type": "object",
                "properties": {
                    "item_id": {"type": "string", "enum": list(CHECKLIST_IDS), "description": "Id."},
                    "status": {"type": "string", "enum": ["answered", "declined"]},
                    "quote": {"type": "string", "description": "Verbatim excerpt of the patient's own words."},
                },
                "required": ["item_id", "status", "quote"],
            },
        },
        "asking": {"type": "string", "enum": [*CHECKLIST_IDS, ""], "description": "Asked id."},
        "enough": {"type": "boolean", "description": "True if nothing more is needed."},
    },
    required=["complaint_code", "facts", "asking"],
)

ALL_TOOLS = [TRIAGE_RESPONSE]

ASK_SLOT = ToolDefinition(
    name="ask_slot",
    description=(
        "Call this when your single follow-up question asks how bad the pain or symptom is (pain_band), "
        "how long it has lasted (duration), or when or how it started (onset), so the patient can tap an "
        "answer. Put the question itself in the question argument: it is the text the patient will read, "
        "so it must be one short warm sentence with exactly one question mark. Never call this together "
        "with triage_response."
    ),
    parameters={
        "slot_type": {
            "type": "string",
            "enum": list(ACTIVE_SLOT_TYPES),
            "description": "The kind of answer the question expects",
        },
        "question": {
            "type": "string",
            "description": "The question to show the patient: one sentence, exactly one question mark",
        },
    },
    required=["slot_type", "question"],
)

# ASK_SLOT is offered to the model only when SLOT_BUTTONS_ENABLED; ALL_TOOLS stays as it was.

EMIT_MAP_PLAN = ToolDefinition(
    name="emit_map_plan",
    description=(
        "Emit a map navigation plan of up to 5 steps using only closed actions "
        "(set_category, set_hours, set_proximity, clear_filters, focus_facility, emphasize, "
        "center_view, search_facilities), facility IDs from the provided candidates, typed integers "
        "within bounds, and closed enums. Emit steps: [] for any health, medical, or symptom "
        "query. Never write answer text, and never rank by wait time."
    ),
    parameters={
        "steps": {
            "type": "array",
            "maxItems": 5,
            "items": {"type": "object"},
        },
    },
    required=["steps"],
)

# EMIT_SHORTLIST_PLAN is used by the one-call shortlist method (D6) only; it is not in ALL_TOOLS.

EMIT_SHORTLIST_PLAN = ToolDefinition(
    name="emit_shortlist_plan",
    description=(
        "Read a family's care-home request once and emit a plan. Set stretch only when the request "
        "states a number of minutes one traveller can go to; otherwise stretch is null. List in "
        "unknown_fields every requested detail among language, cost, waitlist and hours. "
        "Never write answer text."
    ),
    parameters={
        "stretch": {
            "type": ["object", "null"],
            "properties": {
                "traveller": {"type": "string"},
                "max_minutes": {"type": "integer"},
            },
            "required": ["traveller", "max_minutes"],
        },
        "unknown_fields": {
            "type": "array",
            "items": {"type": "string", "enum": ["language", "cost", "waitlist", "hours"]},
        },
    },
    required=["stretch", "unknown_fields"],
)
