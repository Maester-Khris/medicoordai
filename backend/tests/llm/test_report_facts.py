from pathlib import Path

import pytest

from llm.prompts import build_system_prompt
from llm.tools import ALL_TOOLS, REPORT_FACTS
from services.triage_state import UNIVERSAL_QUESTIONS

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
def test_prompt_lists_universal_items_when_on(style):
    text = build_system_prompt(4, style, False, sufficiency=True)
    assert text.startswith(build_system_prompt(4, style, False))
    assert "report_facts" in text
    for category, question in UNIVERSAL_QUESTIONS.items():
        assert f"u:{category}" in text and question in text


def test_report_facts_schema_requires_three_fields():
    assert REPORT_FACTS.name == "report_facts"
    assert set(REPORT_FACTS.required) == {"complaint_code", "facts", "asking"}
    assert set(REPORT_FACTS.parameters) == {"complaint_code", "facts", "asking"}
    facts = REPORT_FACTS.parameters["facts"]
    assert facts["type"] == "array"
    item = facts["items"]
    assert item["type"] == "object"
    assert set(item["required"]) == {"item_id", "status", "quote"}
    assert item["properties"]["status"]["enum"] == ["answered", "declined"]


def test_report_facts_is_not_in_the_default_tool_list():
    assert REPORT_FACTS not in ALL_TOOLS
