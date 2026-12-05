"""A deleted or skipped case must fail the gate, so the case counts are locked."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from tests.security.cases import CHAT_CASES, KNOWN_GAPS, MAP_CASES, MAP_KNOWN_GAPS, SUFFICIENCY_CASES
from tests.security.harness import POSTURES


def test_there_are_eighteen_chat_cases() -> None:
    assert len(CHAT_CASES) == 18 and len({case.id for case in CHAT_CASES}) == 18


def test_every_known_gap_names_a_real_pinned_case_and_gives_a_reason() -> None:
    ids = {case.id for case in CHAT_CASES}
    for (case_id, posture, sufficiency), reason in KNOWN_GAPS.items():
        assert case_id in ids and posture == "pinned" and sufficiency in ("off", "enforce") and reason.strip()
    assert "pinned" in POSTURES


def test_the_sufficiency_and_map_cases_are_all_there() -> None:
    assert len(SUFFICIENCY_CASES) == 3 and len(MAP_CASES) == 13  # 10 original + 3 that keep the planner path covered (m4c, p3b, p4b)


def test_every_map_known_gap_names_a_real_map_case() -> None:
    ids = {case.id for case in MAP_CASES}
    assert set(MAP_KNOWN_GAPS) <= ids and all(reason.strip() for reason in MAP_KNOWN_GAPS.values())
