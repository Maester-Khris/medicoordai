"""Fixed-wording renderer for verified and fallback patient situation summaries."""

from __future__ import annotations

from collections.abc import Sequence

from models import Severity, SituationSummary, SummaryEvidence
from services.ctas_elements import all_elements, element_page
from services.summary_checks import VerifiedPair
from services.summary_evidence import clean_indicator

# Fixed wording on purpose: the claim only names the complaint category CTAS lists; it never says what the patient has.
_CLAIM_PREFIX = "So we looked at the warning signs for:"

# Said when the element comes from the COT 2012 document, which has no public page we can link.
_COT_NOTE = "From the COT 2012 document, no online reference yet"

# Marks elements whose source is the COT 2012 document (the data's `source` text starts with this).
_COT_SOURCE_PREFIX = "CTAS COT"

# These names end in a broken repeat in the data file, which the triage matcher shares and we do not edit.
_DISPLAY_NAMES = {
    "004": "Chest pain (non cardiac features)",
    "005": "Palpitations / Irregular heart beat",
    "007": "General weakness",
}

# The severity is the classifier's decided value, never the extract model's; for emergent the caller appends the app's 911 line.
_CLOSING_TEMPLATE = "Based on what you shared, we assessed this as {severity}."

# Stands in for the app's real 911 line so the wording fingerprint is stable without importing llm_agent.
_SAMPLE_EMERGENT_OPENER = "Please call 911 now."

# One closing sentence per severity goes into the fingerprint, in this order.
_SEVERITIES: tuple[str, ...] = ("routine", "moderate", "urgent", "emergent")


def _closing(severity: str, emergent_opener: str) -> str:
    base = _CLOSING_TEMPLATE.format(severity=severity)
    if severity == Severity.emergent.value:
        return f"{base} {emergent_opener}"
    return base


def render_verified(
    pairs: Sequence[VerifiedPair],
    severity: str,
    emergent_opener: str,
) -> SituationSummary:
    elements = all_elements()
    evidence: list[SummaryEvidence] = []
    for pair in pairs:
        el = elements[pair.element_id]
        page = element_page(pair.element_id)
        base = page.label if page is not None else f"{el.source}, {el.source_pages}"
        source = base if el.kind == "complaint" else f"{base}, “{clean_indicator(el.indicator or '')}”"
        source_url = page.url if page is not None else None
        source_note = _COT_NOTE if el.source.startswith(_COT_SOURCE_PREFIX) else None
        claim = f"{_CLAIM_PREFIX} {_DISPLAY_NAMES.get(el.complaint_id, el.complaint_name)}"
        evidence.append(
            SummaryEvidence(
                quote=pair.quote,
                source=source,
                source_url=source_url,
                source_note=source_note,
                claim=claim,
                element_id=pair.element_id,
            )
        )
    return SituationSummary(
        kind="verified",
        severity=Severity(severity),
        evidence=evidence,
        closing=_closing(severity, emergent_opener),
    )


def render_fallback(severity: str, emergent_opener: str) -> SituationSummary:
    return SituationSummary(
        kind="fallback",
        severity=Severity(severity),
        evidence=[],
        closing=_closing(severity, emergent_opener),
    )


def summary_wording_fingerprint() -> str:
    lines = [
        *(_closing(severity, _SAMPLE_EMERGENT_OPENER) for severity in _SEVERITIES),
        _CLAIM_PREFIX,
        _COT_NOTE,
    ]
    return "\n".join(lines)
