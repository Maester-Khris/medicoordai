import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.triage_eval import check_facility_groundedness

FACILITY = {
    "id": "fac-001",
    "name": "Toronto General Hospital",
    "address": "200 Elizabeth St, Toronto",
    "distanceKm": 1.2,
}


class TestCheckFacilityGroundedness:
    def test_grounded_when_facility_name_present(self):
        text = "Please head to Toronto General Hospital right away."
        result = check_facility_groundedness(text, FACILITY)
        assert result == {"grounded": True, "facility_name": "Toronto General Hospital"}

    def test_not_grounded_when_facility_name_absent(self):
        text = "Please head to the nearest hospital right away."
        result = check_facility_groundedness(text, FACILITY)
        assert result == {"grounded": False, "facility_name": "Toronto General Hospital"}

    def test_case_insensitive_match(self):
        text = "please head to toronto general hospital right away."
        result = check_facility_groundedness(text, FACILITY)
        assert result["grounded"] is True

    def test_no_facility_returns_none_grounded(self):
        result = check_facility_groundedness("Call 211 or search online.", None)
        assert result == {"grounded": None, "facility_name": None}


# --- reply_problem: raw model text that leaked into a patient-facing reply (strings from the 2026-11 eval runs) ---
import pytest

from services.triage_eval import reply_problem

LEAKS = [
    'We need to output the function call.{   "triage_response": {     "severity": "moderate",     "information_suff',
    'We need to output function call.{   "severity": "moderate",   "information_sufficient": true }',
    'We need to call triage_response with severity moderate, info sufficient true, patient_id unknown? We have no p',
    "We need to output the triage_response call now.**Severity:** urgent – your child needs medical evaluation promptly.",
    'We need to call triage_response.{   "severity": "urgent",   "information_sufficient": true,   "summary": "Pati',
    # ensure_911_first prepends this before the guard runs, so the leak no longer starts with "{" or "We"
    'Please call 911 now. We need to output the function call.{ "severity": "emergent", "information_sufficient": true }',
    'Please call 911 now. { "severity": "emergent", "reasoning": "chest pain" } and head to Toronto General Hospital.',
    "Go to Toronto General Hospital. The tool call is triage_response with severity urgent.",
    'Severity is urgent. {"information_sufficient": true} Please go to Toronto General Hospital soon.',
]

REAL_REPLIES = [
    "Please call 911 now. Toronto General Hospital is about 1.2 km away and can help you quickly.",
    "Based on what you've told me, this looks urgent. Please head to Toronto General Hospital soon.",
    "We need to get you care soon: please go to Toronto General Hospital within the next hour.",
    "This looks moderate. A walk-in clinic such as Toronto General Hospital can see you today. If it gets worse, call 911.",
    "I'm sorry you're feeling unwell. I'd suggest Toronto General Hospital; the call centre there is open all night.",
]


@pytest.mark.parametrize("text", LEAKS)
def test_leaked_model_text_is_not_prose(text: str) -> None:
    assert reply_problem(text, FACILITY) == "not_prose"
    assert reply_problem(text, None) == "not_prose"


@pytest.mark.parametrize("text", REAL_REPLIES)
def test_real_replies_are_not_flagged(text: str) -> None:
    assert reply_problem(text, FACILITY) is None
