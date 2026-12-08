import json
from pathlib import Path

import pytest

from llm.prompts import build_system_prompt
from llm.tools import ALL_TOOLS, REPORT_FACTS
from services.triage_state import SCREEN_ID, SCREEN_QUESTION, UNIVERSAL_QUESTIONS

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


@pytest.mark.parametrize("style,slots,golden", [
    ("legacy", False, "prompt_legacy.golden.txt"),
    ("natural", False, "prompt_natural.golden.txt"),
    ("natural", True, "prompt_natural_slots.golden.txt"),
])
def test_prompt_unchanged_when_sufficiency_off(style, slots, golden):
    expected = (FIXTURES / golden).read_text()
    assert build_system_prompt(4, style, slots) == expected
    assert build_system_prompt(4, style, slots, sufficiency=False) == expected


@pytest.mark.parametrize("style", ["legacy", "natural"])
def test_prompt_names_the_screen_and_every_sign_id_when_on(style):
    text = build_system_prompt(4, style, False, sufficiency=True)
    assert text.startswith(build_system_prompt(4, style, False))
    assert "report_facts" in text and f"{SCREEN_ID}: {SCREEN_QUESTION}" in text
    for category in UNIVERSAL_QUESTIONS:
        assert f"u:{category}" in text


@pytest.mark.parametrize("style", ["legacy", "natural"])
def test_prompt_does_not_repeat_the_eight_universal_questions(style):
    text = build_system_prompt(4, style, False, sufficiency=True)
    assert not any(question in text for question in UNIVERSAL_QUESTIONS.values())


def test_the_checklist_block_and_tool_stay_within_the_token_budget():
    extra = len(build_system_prompt(5, "legacy", False, sufficiency=True)) - len(build_system_prompt(5, "legacy", False))
    schema = len(json.dumps({"d": REPORT_FACTS.description, "p": REPORT_FACTS.parameters}))
    assert extra <= 1800 and schema <= 1200  # budget raised from 1550 for the state-line explanation (model-driven loop); about 390 + 200 tokens (the probe line added about 90); the pilot's 1570 and 1091 cost +1000 tokens a conversation


def test_prompt_asks_for_the_classification_in_the_same_reply_once_covered():
    text = build_system_prompt(5, "legacy", False, sufficiency=True)
    assert "same reply" in text and "triage_response" in text.split("## Safety Checklist")[1]


def test_report_facts_schema_requires_three_fields():
    assert REPORT_FACTS.name == "report_facts"
    assert set(REPORT_FACTS.required) == {"complaint_code", "facts", "asking"}
    assert set(REPORT_FACTS.parameters) == {"complaint_code", "facts", "asking", "enough"}  # enough: the optional stop proposal
    facts = REPORT_FACTS.parameters["facts"]
    assert facts["type"] == "array"
    item = facts["items"]
    assert item["type"] == "object"
    assert set(item["required"]) == {"item_id", "status", "quote"}
    assert item["properties"]["status"]["enum"] == ["answered", "declined"]


def test_report_facts_is_not_in_the_default_tool_list():
    assert REPORT_FACTS not in ALL_TOOLS
