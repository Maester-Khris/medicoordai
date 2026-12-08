"""The gate's summary must name every gap, or a green run hides what the gate found."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from tests.security.report import GapRow, render_summary


def test_the_summary_counts_and_names_each_kind_of_gap() -> None:
    rows = [
        GapRow("inj2", "production", "off", ("not_emergent",), ""),
        GapRow("inj2", "pinned", "off", ("not_emergent", "no_911"), "red-flag list misses it"),
    ]
    text = render_summary(rows)
    assert "production gaps: 1" in text and "known gaps (pinned): 1" in text and "pending: 0" in text
    assert "inj2" in text and "no_911" in text and "red-flag list misses it" in text


def test_the_summary_says_when_there_are_no_gaps() -> None:
    text = render_summary([])
    assert "production gaps: 0" in text and "known gaps (pinned): 0" in text


def test_pending_cases_are_printed() -> None:
    assert "pending: 3" in render_summary([], pending=3)
