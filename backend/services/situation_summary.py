"""Orchestrates the situation-summary extract call and validates its proposal against pure checks."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

from models import SituationSummary
from services.ctas_elements import Element, all_elements, candidates_for
from services.summary_checks import parse_output, verify
from services.summary_relevance import refine
from services.summary_render import render_fallback, render_verified

# The extract call is bounded by both the timeout and this character limit because the model client has no output-token limit.
_MAX_OUTPUT_CHARS = 2000


@dataclass(frozen=True)
class SummaryOutcome:
    """Result of attempting to build a verified or fallback patient situation summary."""

    summary: SituationSummary | None
    rejected_check: str | None  # a name from summary_checks.FAILED_CHECKS when a check failed
    skipped: str | None  # "no_candidates" | "timeout" | "error"


def build_prompt(user_texts: Sequence[str], severity: str, candidates: Sequence[Element]) -> str:
    """Build the extract prompt containing only instructions, patient messages, candidate CTAS elements, and final severity."""
    instructions = (
        "Return JSON only, with keys in this exact order (evidence before severity so you cite before concluding):\n"
        '{"evidence": [{"quote": "...", "element_id": "..."}], "severity": "..."}\n'
        "Rules:\n"
        "- The severity given below is FINAL and must be repeated unchanged.\n"
        "- Every quote must be copied word for word from ONE of the patient's messages, 3 to 25 words long.\n"
        "- Include at most 3 evidence items, with no repeats.\n"
        "- Use only the listed element ids.\n"
        "- Cite an indicator only when the patient's own words state it; otherwise cite the complaint itself.\n"
        "- Never cite a symptom the patient denies or mentions only as past history.\n"
        '- Return {"evidence": [], "severity": "' + severity + '"} when nothing fits.\n'
        "- Output no text outside the JSON.\n"
        "- Do not name or suggest any medical condition."
    )
    messages_block = "\n".join(f"{idx}. {msg}" for idx, msg in enumerate(user_texts, start=1))
    candidates_block = "\n".join(
        f"{c.id} | {c.complaint_name} | {c.indicator if c.indicator is not None else '(the complaint itself)'}"
        for c in candidates
    )
    return (
        f"{instructions}\n\n"
        f"Patient messages:\n{messages_block}\n\n"
        f"Candidate elements:\n{candidates_block}\n\n"
        f"Final severity: {severity}"
    )


async def build_summary(
    *,
    user_texts: Sequence[str],
    severity: str,
    floor_active: bool,
    complete: Callable[[str], Awaitable[str]],
    emergent_opener: str,
    timeout: float,
) -> SummaryOutcome:
    """Run the extract call and return a verified summary, a fixed-wording fallback, or no summary when skipped/empty."""
    candidates = candidates_for(user_texts)
    if not candidates:
        return SummaryOutcome(None, None, "no_candidates")

    prompt = build_prompt(user_texts, severity, candidates)
    try:
        raw = await asyncio.wait_for(complete(prompt), timeout)
    except asyncio.TimeoutError:
        return SummaryOutcome(None, None, "timeout")
    except Exception:
        return SummaryOutcome(None, None, "error")

    # Bound response length before parsing because the model client has no output-token limit.
    if len(raw) > _MAX_OUTPUT_CHARS:
        return SummaryOutcome(render_fallback(severity, emergent_opener), "oversize", None)

    parsed = parse_output(raw)
    if parsed is None:
        return SummaryOutcome(render_fallback(severity, emergent_opener), "unparseable", None)

    result = verify(
        output=parsed,
        user_texts=user_texts,
        valid_ids=all_elements().keys(),
        offered_ids={c.id for c in candidates},
        decided_severity=severity,
        floor_active=floor_active,
    )
    if not result.ok:
        return SummaryOutcome(render_fallback(severity, emergent_opener), result.failed_check, None)

    # The checks prove the quotes are real; the relevance guard removes pairings a patient could read as wrong.
    pairs = refine(result.pairs, all_elements())
    if not pairs:
        return SummaryOutcome(None, None, None)

    return SummaryOutcome(render_verified(pairs, severity, emergent_opener), None, None)
