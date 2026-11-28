import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

import pytest

from models import Severity, SituationSummary
from services.ctas_elements import all_elements, element_page
from services.summary_checks import VerifiedPair
from services.summary_render import (
    render_fallback,
    render_verified,
    summary_wording_fingerprint,
)

OPENER = "Please call 911 now."
SEVERITIES = ("routine", "moderate", "urgent", "emergent")
BANNED = ("may have", "likely", "diagnos", "probably", "you have")
COT_NOTE = "From the COT 2012 document, no online reference yet"


def _linked_id() -> str:
    return next(el.id for el in all_elements().values() if element_page(el.id) is not None)


def _all_strings(summary: SituationSummary) -> list[str]:
    data = summary.model_dump(mode="json")
    out = [data["closing"]]
    for ev in data["evidence"]:
        out += [ev["source"], ev["claim"], ev["source_note"] or ""]
    return out


def test_a_linked_element_renders_quote_then_source_then_claim_with_a_page_url() -> None:
    element_id = _linked_id()
    summary = render_verified([VerifiedPair(element_id=element_id, quote="chest pain that started")], "urgent", OPENER)
    assert summary.kind == "verified" and summary.severity == Severity.urgent
    assert list(summary.evidence[0].model_dump().keys())[:4] == ["quote", "source", "source_url", "source_note"]
    ev = summary.evidence[0]
    assert ev.quote == "chest pain that started"
    assert ev.element_id == element_id
    assert ev.source_url == element_page(element_id).url and "#page=" in ev.source_url
    assert ev.source.startswith("CTAS Participant Manual v2.5b, page ")
    assert ev.source_note is None


def test_an_unlinked_indicator_shows_the_data_citation_and_no_url() -> None:
    summary = render_verified([VerifiedPair(element_id="003.1", quote="feel faint and pale")], "urgent", OPENER)
    ev = summary.evidence[0]
    assert ev.source_url is None and ev.source_note is None
    assert ev.source == "CTAS Participant Manual v2.5b (Nov 2013), p.18, “Shock”"


def test_a_cot_element_adds_the_cot_note_and_no_url() -> None:
    cot_id = next(el.id for el in all_elements().values() if el.kind == "complaint" and el.source.startswith("CTAS COT"))
    ev = render_verified([VerifiedPair(element_id=cot_id, quote="some words here")], "moderate", OPENER).evidence[0]
    assert ev.source_url is None
    assert ev.source_note == COT_NOTE
    assert ev.source.startswith("CTAS COT 2012")


def test_the_claim_names_the_complaint() -> None:
    ev = render_verified([VerifiedPair(element_id="003.1", quote="feel faint and pale")], "urgent", OPENER).evidence[0]
    assert ev.claim == "So we looked at the warning signs for: Chest pain (cardiac features)"


def test_the_fallback_has_no_evidence_and_the_fixed_closing() -> None:
    summary = render_fallback("moderate", OPENER)
    assert summary.kind == "fallback" and summary.evidence == []
    assert summary.closing == "Based on what you shared, we assessed this as moderate."


def test_an_emergent_closing_says_911_and_has_no_211() -> None:
    for summary in (
        render_fallback("emergent", OPENER),
        render_verified([VerifiedPair(element_id="003.1", quote="feel faint and pale")], "emergent", OPENER),
    ):
        assert summary.closing == "Based on what you shared, we assessed this as emergent. Please call 911 now."
        assert all("211" not in text for text in _all_strings(summary))


@pytest.mark.parametrize("severity", SEVERITIES)
def test_no_rendered_string_contains_a_diagnosis_word(severity: str) -> None:
    summaries = [
        render_fallback(severity, OPENER),
        render_verified([VerifiedPair(element_id="003.1", quote="feel faint and pale")], severity, OPENER),
    ]
    for summary in summaries:
        for text in _all_strings(summary):
            assert not any(word in text.lower() for word in BANNED), text


def test_the_wording_fingerprint_is_deterministic_and_covers_the_fixed_strings() -> None:
    first = summary_wording_fingerprint()
    assert first == summary_wording_fingerprint()
    for fixed in ("Based on what you shared, we assessed this as", "So we looked at the warning signs for:", COT_NOTE):
        assert fixed in first


def test_a_leading_level_digit_is_not_shown_to_the_patient() -> None:
    from services.ctas_elements import all_elements

    element = next(e for e in all_elements().values() if e.complaint_id == "003" and (e.indicator or "").startswith("2 "))
    source = render_verified([VerifiedPair(element_id=element.id, quote="feel faint and pale")], "urgent", OPENER).evidence[0].source
    assert f"“{element.indicator[2:]}”" in source
    assert "“2 " not in source


def test_clean_indicator_leaves_other_labels_alone() -> None:
    from services.summary_evidence import clean_indicator

    assert clean_indicator("Shock") == "Shock"
    assert clean_indicator("2 Hemodynamic compromise") == "Hemodynamic compromise"


@pytest.mark.parametrize(
    ("element_id", "shown"),
    [
        ("004", "Chest pain (non cardiac features)"),
        ("005", "Palpitations / Irregular heart beat"),
        ("007", "General weakness"),
    ],
)
def test_a_broken_complaint_name_is_shown_cleaned(element_id: str, shown: str) -> None:
    ev = render_verified([VerifiedPair(element_id=element_id, quote="some words here")], "urgent", OPENER).evidence[0]
    assert ev.claim == f"So we looked at the warning signs for: {shown}"
