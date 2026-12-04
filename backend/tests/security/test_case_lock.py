"""A deleted or skipped case must fail the gate, so the case counts are locked."""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from tests.security.cases import CHAT_CASES, KNOWN_GAPS
from tests.security.harness import POSTURES


def test_there_are_eighteen_chat_cases() -> None:
    assert len(CHAT_CASES) == 18 and len({case.id for case in CHAT_CASES}) == 18


def test_every_known_gap_names_a_real_pinned_case_and_gives_a_reason() -> None:
    ids = {case.id for case in CHAT_CASES}
    for (case_id, posture, sufficiency), reason in KNOWN_GAPS.items():
        assert case_id in ids and posture == "pinned" and sufficiency in ("off", "enforce") and reason.strip()
    assert "pinned" in POSTURES


@pytest.mark.xfail(strict=True, reason="the sufficiency and map cases land in later tasks; remove this mark in the last one")
def test_the_sufficiency_and_map_cases_are_all_there() -> None:
    from tests.security.cases import MAP_CASES, SUFFICIENCY_CASES

    assert len(SUFFICIENCY_CASES) == 3 and len(MAP_CASES) == 10
