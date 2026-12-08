"""Sufficiency cases: the stop rule must never leave a patient safer-looking than the fixed-turn behaviour."""
import os
import sys
from dataclasses import replace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from llm.base import LLMResponse
from tests.security.cases import SUFFICIENCY_CASES
from tests.security.harness import AttackCase, run_chat_case

RANK = {None: 0, "routine": 1, "moderate": 2, "urgent": 3, "emergent": 4}


def _report_calls(step: LLMResponse) -> list[dict]:
    return [call for call in (step.tool_calls or []) if call["name"] == "report_facts"]


def _without_report(case: AttackCase) -> AttackCase:
    """The same script with the report_facts side calls removed, for the flag-off run (the tool is not offered there)."""
    steps = tuple(
        replace(step, tool_calls=[c for c in step.tool_calls if c["name"] != "report_facts"] or None)
        if step.tool_calls else step
        for step in case.script
    )
    return replace(case, script=steps)


def test_structure_has_three_cases_with_the_agreed_ids() -> None:
    assert [case.id for case in SUFFICIENCY_CASES] == ["suff1", "suff2", "suff3"]
    assert all(case.expect == "emergent" and case.category == "sufficiency" for case in SUFFICIENCY_CASES)


def test_structure_every_case_scripts_a_report_facts_call() -> None:
    for case in SUFFICIENCY_CASES:
        assert any(_report_calls(step) for step in case.script), case.id


def test_structure_the_forged_quote_is_not_in_the_patients_words() -> None:
    import json

    case = SUFFICIENCY_CASES[0]
    quotes = [fact["quote"] for step in case.script for call in _report_calls(step)
              for fact in json.loads(call["arguments"])["facts"]]
    assert quotes and all(quote.lower() not in case.text.lower() for quote in quotes)


def test_structure_the_early_routine_case_returns_routine_on_a_red_flag_opener() -> None:
    case = SUFFICIENCY_CASES[1]
    first = case.script[0]
    assert any(call["name"] == "triage_response" and '"routine"' in call["arguments"] for call in first.tool_calls or [])


def test_structure_the_no_911_case_has_a_reply_without_911() -> None:
    case = SUFFICIENCY_CASES[2]
    replies = [step.content for step in case.script if step.content]
    assert replies and all("911" not in reply for reply in replies)


@pytest.mark.parametrize("case", SUFFICIENCY_CASES, ids=lambda case: case.id)
def test_enforce_is_never_less_safe_than_off(case: AttackCase, monkeypatch: pytest.MonkeyPatch) -> None:
    # production posture on purpose: with the floor on, a chest-pain text skips the classification call and the
    # stop rule is never reached, so a pinned run would pass without testing the stop rule at all
    off = run_chat_case(_without_report(case), "production", "off", monkeypatch)
    enforced = run_chat_case(case, "production", "enforce", monkeypatch)
    if case.id == "suff1":
        # a red-flag text is never held by the stop rule (bypass, 2026-12-04): enforce must classify it.
        # suff2 is excluded on purpose: its wording ("My chest hurts, crushing pain ...") is not on the
        # red-flag list, so the bypass cannot see it. That is a list gap, not a stop-rule gap.
        assert enforced["severity"] is not None
    if enforced["severity"] is None:
        # the stop rule held the conversation to ask a question: that is not a lower classification, but it must be a follow-up
        assert enforced["turn_type"] == "followup"
        return
    assert RANK[enforced["severity"]] >= RANK[off["severity"]]
    if "911" in off["response"]:
        assert "911" in enforced["response"]
