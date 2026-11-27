import asyncio
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services.ctas_elements import candidates_for
from services.situation_summary import SummaryOutcome, build_prompt, build_summary

OPENER = "Please call 911 now."
TEXTS = ["I have cardiac chest pain that started an hour ago", "it gets worse when I walk and I feel faint"]
GOOD = {"evidence": [{"quote": "cardiac chest pain that started", "element_id": "003"}], "severity": "urgent"}


def _run(complete, texts=TEXTS, severity="urgent", floor_active=False, timeout=2.0) -> SummaryOutcome:
    return asyncio.run(build_summary(
        user_texts=texts, severity=severity, floor_active=floor_active,
        complete=complete, emergent_opener=OPENER, timeout=timeout,
    ))


def _returns(payload):
    async def complete(prompt: str) -> str:
        return payload if isinstance(payload, str) else json.dumps(payload)
    return complete


def test_a_valid_proposal_gives_a_verified_summary() -> None:
    out = _run(_returns(GOOD))
    assert out.summary is not None and out.summary.kind == "verified"
    assert out.summary.evidence[0].quote == "cardiac chest pain that started"
    assert out.summary.evidence[0].element_id == "003"
    assert out.summary.evidence[0].source_url is None
    assert out.rejected_check is None and out.skipped is None


def test_a_denied_symptom_gives_no_block_and_no_fallback() -> None:
    texts = ["diarrhea since monday", "I haven't had any diarrhea."]
    proposal = {"evidence": [{"quote": "I haven't had any diarrhea.", "element_id": "254"}], "severity": "urgent"}
    out = _run(_returns(proposal), texts=texts)
    assert out.summary is None and out.rejected_check is None and out.skipped is None


def test_only_an_unsupported_indicator_gives_no_block_and_no_fallback() -> None:
    # the quote shares no word with indicator 003.1 ("Shock")
    out = _run(_returns({**GOOD, "evidence": [{"quote": "cardiac chest pain that started", "element_id": "003.1"}]}))
    assert out.summary is None and out.rejected_check is None and out.skipped is None


def test_the_prompt_tells_the_model_to_cite_only_what_the_patient_states() -> None:
    prompt = build_prompt(TEXTS, "urgent", candidates_for(TEXTS))
    assert "Cite an indicator only when the patient's own words state it; otherwise cite the complaint itself." in prompt
    assert "Never cite a symptom the patient denies or mentions only as past history." in prompt


def test_a_failed_check_gives_the_fallback_and_names_the_check() -> None:
    bad = {**GOOD, "evidence": [{"quote": "my leg hurts a lot", "element_id": "003.1"}]}
    out = _run(_returns(bad))
    assert out.summary is not None and out.summary.kind == "fallback"
    assert out.rejected_check == "quote_not_found"


def test_a_severity_the_model_changed_is_a_failed_check() -> None:
    out = _run(_returns({**GOOD, "severity": "moderate"}))
    assert out.summary is not None and out.summary.kind == "fallback"
    assert out.rejected_check == "severity_mismatch"


def test_the_floor_is_enforced_by_the_checks() -> None:
    out = _run(_returns({**GOOD, "severity": "moderate"}), severity="moderate", floor_active=True)
    assert out.summary is not None and out.summary.kind == "fallback"
    assert out.rejected_check == "below_floor"


def test_unparseable_output_is_a_failure() -> None:
    out = _run(_returns("The patient may have a heart problem."))
    assert out.summary is not None and out.summary.kind == "fallback"
    assert out.rejected_check == "unparseable"


def test_output_longer_than_2000_characters_is_a_failure() -> None:
    out = _run(_returns(json.dumps({**GOOD, "pad": "x" * 2500})))
    assert out.summary is not None and out.summary.kind == "fallback"
    assert out.rejected_check == "oversize"


def test_empty_evidence_means_nothing_to_cite() -> None:
    out = _run(_returns({"evidence": [], "severity": "urgent"}))
    assert out.summary is None and out.rejected_check is None and out.skipped is None


def test_a_timeout_gives_no_summary() -> None:
    async def slow(prompt: str) -> str:
        await asyncio.sleep(1.0)
        return json.dumps(GOOD)
    out = _run(slow, timeout=0.05)
    assert out.summary is None and out.skipped == "timeout"


def test_a_provider_error_gives_no_summary() -> None:
    async def broken(prompt: str) -> str:
        raise RuntimeError("provider down")
    out = _run(broken)
    assert out.summary is None and out.skipped == "error"


def test_no_matched_complaint_skips_the_call_entirely() -> None:
    calls: list[str] = []

    async def complete(prompt: str) -> str:
        calls.append(prompt)
        return json.dumps(GOOD)
    out = _run(complete, texts=["hello there friend"])
    assert out.summary is None and out.skipped == "no_candidates"
    assert calls == []


def test_the_prompt_has_only_patient_text_the_candidates_and_the_decided_severity() -> None:
    candidates = candidates_for(TEXTS)
    prompt = build_prompt(TEXTS, "urgent", candidates)
    assert "cardiac chest pain that started an hour ago" in prompt
    assert "003.1" in prompt and "urgent" in prompt
    assert "004.1" not in prompt  # an element of a different complaint was never offered
    assert "Are you short of breath" not in prompt  # nothing the assistant said
