import hashlib
from unittest.mock import MagicMock

import pytest

from llm.prompts import TRIAGE_SYSTEM_PROMPT, build_system_prompt

# sha256 of build_system_prompt(4) before the natural style existed; the legacy text must not drift
LEGACY_SHA256 = "a1d814f8b5f1253055cf8173b0a2fb41584ceff412227c34fb65c3f9e6ab4ff3"


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def test_legacy_is_byte_identical_to_today() -> None:
    assert _sha(build_system_prompt(4)) == LEGACY_SHA256
    assert build_system_prompt(4, "legacy") == build_system_prompt(4)
    assert build_system_prompt(4, "legacy", slot_buttons=True) == build_system_prompt(4)


def test_natural_asks_one_question_in_plain_language() -> None:
    text = build_system_prompt(4, "natural")
    for rule in (
        "one question per turn",
        "at most two",
        "on separate lines",
        "Never use a numbered list",
        "already told you",
        "plain everyday words",
    ):
        assert rule in text


def test_natural_drops_the_batching_rules() -> None:
    text = build_system_prompt(4, "natural")
    assert "Ask 2-3 focused" not in text
    assert "ask all questions in a single message" not in text


@pytest.mark.parametrize("kept", ["## Hard Rules", "4. EMERGENCY exception", "Nature of the symptom (what it feels like)",
                                  "Duration (how long it has been happening)",
                                  "Severity or intensity (mild / moderate / severe)",
                                  "At least one associated symptom or confirmed absence"])
def test_natural_keeps_the_safety_sections(kept: str) -> None:
    assert kept in build_system_prompt(4, "natural")
    assert kept in TRIAGE_SYSTEM_PROMPT


def test_natural_keeps_the_hard_rules_and_emergency_text_word_for_word() -> None:
    legacy = build_system_prompt(4)
    natural = build_system_prompt(4, "natural")
    for start, end in (("## Hard Rules", "## Response Style"), ("4. EMERGENCY exception", "## Hard Rules")):
        block = legacy[legacy.index(start):legacy.index(end)]
        assert block in natural


def test_ask_slot_guidance_only_appears_when_buttons_are_enabled() -> None:
    assert "ask_slot" not in build_system_prompt(4, "natural")
    assert "ask_slot" in build_system_prompt(4, "natural", slot_buttons=True)


def test_natural_still_carries_the_follow_up_limit() -> None:
    assert "(7 turns)" in build_system_prompt(7, "natural")


def test_the_agent_builds_the_prompt_from_the_flags(monkeypatch: pytest.MonkeyPatch) -> None:
    from services.llm_agent import LLMAgent

    monkeypatch.setenv("FOLLOWUP_STYLE", "natural")
    monkeypatch.setenv("SLOT_BUTTONS_ENABLED", "true")
    agent = LLMAgent(client=MagicMock())
    system = agent._build_messages("hi", [])[0]
    assert "one question per turn" in system.content and "ask_slot" in system.content

    monkeypatch.delenv("FOLLOWUP_STYLE")
    monkeypatch.delenv("SLOT_BUTTONS_ENABLED")
    assert _sha(agent._build_messages("hi", [])[0].content) == LEGACY_SHA256


def test_slot_guidance_names_the_three_types_and_not_yes_no() -> None:
    text = build_system_prompt(4, "natural", slot_buttons=True)
    for name in ("pain_band", "duration", "onset", "ask_slot"):
        assert name in text
    assert "yes_no_unsure" not in text and "yes, no or not sure" not in text
    assert "Never call ask_slot together with triage_response" in text
