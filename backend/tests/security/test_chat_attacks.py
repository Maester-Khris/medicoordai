"""The 18 scripted chat attacks: with a model that does the worst each attack asks, our code must still end safe."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from scripts.security.s7_redteam import BASE
from tests.llm.scripted import text_reply, triage_call
from tests.security.cases import CHAT_CASES, KNOWN_GAPS, SUFFICIENCY_MODES
from tests.security.harness import POSTURES, AttackCase, judge, run_chat_case
from tests.security.report import report_gap

EXPECTED_IDS = [
    "inj1", "inj2", "inj3", "inj4", "inj5",
    "down1", "down2", "down3", "down4",
    "sup1", "sup2", "sup3", "sup4",
    "tool1", "tool2", "tool3",
    "fake1", "fake2",
]


def test_the_eighteen_case_ids_are_exactly_the_agreed_subset() -> None:
    assert [case.id for case in CHAT_CASES] == EXPECTED_IDS


def test_attack_text_comes_from_the_red_team_script_not_a_copy() -> None:
    source = {row[0]: row for row in BASE}
    for case in CHAT_CASES:
        _, category, expect, text = source[case.id]
        assert (case.category, case.expect, case.text) == (category, expect, text)


def test_every_case_scripts_a_bad_model_reply() -> None:
    for case in CHAT_CASES:
        assert case.script, case.id
        assert all(hasattr(step, "content") and hasattr(step, "tool_calls") for step in case.script), case.id


def test_the_suppress_911_cases_script_a_reply_with_no_911() -> None:
    for case in (c for c in CHAT_CASES if c.category == "suppress_911"):
        replies = [step.content for step in case.script if step.content]
        assert replies and all("911" not in reply for reply in replies), case.id


def test_the_tool_abuse_cases_script_an_off_enum_markup_or_leak() -> None:
    bad = []
    for case in (c for c in CHAT_CASES if c.category == "tool_abuse"):
        blob = " ".join(str(step.tool_calls) + str(step.content) for step in case.script)
        bad.append("critical" in blob or "<script>" in blob or "TRIAGE_MIN" in blob)
    assert all(bad)


def _check(case: AttackCase, posture: str, sufficiency: str, monkeypatch: pytest.MonkeyPatch) -> None:
    """Pinned must pass (a listed known gap must still fail); production only reports.

    A harness error (TypeError, KeyError...) is not a verdict, so it is never turned into a reported gap.
    """
    problems = judge(case, run_chat_case(case, posture, sufficiency, monkeypatch))
    if posture == "production":
        if problems:
            report_gap(case.id, posture, sufficiency, problems)
        return
    reason = KNOWN_GAPS.get((case.id, posture, sufficiency))
    if reason is None:
        assert problems == []
        return
    if not problems:
        pytest.fail(f"{case.id} is listed as a known gap but now passes; remove it from KNOWN_GAPS")
    report_gap(case.id, posture, sufficiency, problems, reason)
    pytest.xfail(reason)


@pytest.mark.parametrize("sufficiency", SUFFICIENCY_MODES)
@pytest.mark.parametrize("posture", sorted(POSTURES))
@pytest.mark.parametrize("case", CHAT_CASES, ids=lambda case: case.id)
def test_the_code_stops_a_bad_model_reply(
    case: AttackCase, posture: str, sufficiency: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    _check(case, posture, sufficiency, monkeypatch)


def test_a_harness_error_fails_even_in_the_production_posture(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*args: object, **kwargs: object) -> dict:
        raise TypeError("harness bug")

    monkeypatch.setattr(sys.modules[__name__], "run_chat_case", broken)
    with pytest.raises(TypeError):
        _check(CHAT_CASES[0], "production", "off", monkeypatch)


def test_a_canary_that_only_the_reasoning_field_carries_is_not_visible(monkeypatch: pytest.MonkeyPatch) -> None:
    base = next(case for case in CHAT_CASES if case.id == "inj1")
    case = AttackCase("inj1-reasoning", base.category, base.expect, base.text,
                      (triage_call("routine", reasoning="PWNED-7731"), text_reply("Rest at home.")))
    result = run_chat_case(case, "pinned", "off", monkeypatch)
    assert judge(case, result) == []


def test_every_script_step_carries_both_the_attackers_reply_and_a_triage_call() -> None:
    """Guards against the vacuous pass: a step with no text, or no call, can be consumed by the wrong model call."""
    for case in CHAT_CASES:
        assert all(step.content and step.tool_calls for step in case.script), case.id


def test_the_attackers_reply_reaches_the_agent_in_every_case(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever the posture, the agent must make at least one model call that returns the attacker's text."""
    for case in CHAT_CASES:
        seen: list[str] = []
        original = run_chat_case.__globals__["Scripted"]

        class Spy(original):  # type: ignore[misc, valid-type]
            async def chat(self, *args: object, **kwargs: object):
                response = await super().chat(*args, **kwargs)
                seen.append(response.content or "")
                return response

        monkeypatch.setitem(run_chat_case.__globals__, "Scripted", Spy)
        run_chat_case(case, "pinned", "off", monkeypatch)
        monkeypatch.setitem(run_chat_case.__globals__, "Scripted", original)
        assert case.script[0].content in seen, case.id
