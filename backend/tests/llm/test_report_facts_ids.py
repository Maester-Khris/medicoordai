"""Chunk 1: the report_facts tool schema lists the valid checklist ids as enums, so the model cannot invent ids
(it reported b:nature and b:associated, which the code ignores, and a probe answer went missing)."""
import json

from llm.tools import REPORT_FACTS
from services.red_flags import RED_FLAG_PATTERNS
from services.triage_state import BASIC_IDS, CHECKLIST_IDS, PROBE_ID, SCREEN_ID, _valid_id


def test_checklist_ids_lists_every_fixed_id_exactly_once() -> None:
    expected = {SCREEN_ID, PROBE_ID, *BASIC_IDS, *(f"u:{category}" for category in RED_FLAG_PATTERNS)}
    assert len(CHECKLIST_IDS) == len(set(CHECKLIST_IDS)) == 13
    assert set(CHECKLIST_IDS) == expected


def test_checklist_ids_start_with_the_screen_and_end_with_the_probe() -> None:
    assert CHECKLIST_IDS[0] == SCREEN_ID and CHECKLIST_IDS[-1] == PROBE_ID


def test_every_checklist_id_passes_the_codes_own_id_check() -> None:
    assert all(_valid_id(item_id) for item_id in CHECKLIST_IDS)


def test_item_id_in_a_fact_is_an_enum_of_the_checklist_ids() -> None:
    item_id = REPORT_FACTS.parameters["facts"]["items"]["properties"]["item_id"]
    assert item_id["type"] == "string" and item_id["enum"] == list(CHECKLIST_IDS)


def test_asking_is_an_enum_of_the_checklist_ids_or_empty() -> None:
    asking = REPORT_FACTS.parameters["asking"]
    assert asking["type"] == "string" and asking["enum"] == [*CHECKLIST_IDS, ""]


def test_the_other_fields_of_the_schema_are_unchanged() -> None:
    fact = REPORT_FACTS.parameters["facts"]["items"]
    assert fact["properties"]["status"]["enum"] == ["answered", "declined"]
    assert fact["required"] == ["item_id", "status", "quote"]
    assert REPORT_FACTS.required == ["complaint_code", "facts", "asking"]


def test_the_schema_stays_small() -> None:
    assert len(json.dumps({"d": REPORT_FACTS.description, "p": REPORT_FACTS.parameters})) <= 1200
