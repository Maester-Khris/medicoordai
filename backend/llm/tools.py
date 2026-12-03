from services.slots import ACTIVE_SLOT_TYPES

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
    description=(
        "Call this on every turn, alongside any follow-up question, with the cumulative facts the patient "
        "has given so far. It is internal bookkeeping and is never shown to the patient."
    ),
    parameters={
        "complaint_code": {
            "type": "string",
            "description": (
                'The code of the best-matching complaint from the codes given, or "" if none.'
            ),
        },
        "facts": {
            "type": "array",
            "description": "Cumulative checklist items answered or declined by the patient so far.",
            "items": {
                "type": "object",
                "properties": {
                    "item_id": {
                        "type": "string",
                        "description": "An id from the checklist (e.g. u:chest_pain).",
                    },
                    "status": {
                        "type": "string",
                        "enum": ["answered", "declined"],
                        "description": "Whether the patient answered or declined the item.",
                    },
                    "quote": {
                        "type": "string",
                        "description": (
                            "A short VERBATIM excerpt of the patient's own words that answers it "
                            "(never the assistant's words)."
                        ),
                    },
                },
                "required": ["item_id", "status", "quote"],
            },
        },
        "asking": {
            "type": "string",
            "description": (
                'The item_id of the single item the assistant is about to ask about, '
                'or "" when not asking.'
            ),
        },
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
