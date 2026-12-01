"""RawModelAdapter and strict SEVERITY: line parser for T7 raw-model arms."""
import re
from dataclasses import dataclass

from llm.base import BaseLLMClient, LLMMessage
from llm.sync import run_sync
from scripts.symptom_eval.system_under_test import SystemTurnResult, SystemUnderTestPort
from services.llm_agent import VALID_SEVERITIES, triage_max_followups

RAW_SYSTEM_INSTRUCTION = """\
You are triaging a patient based on their symptoms. Classify their urgency using exactly one of these four severity levels:
- routine   — non-urgent, can wait days (minor cold, routine check-up)
- moderate  — should be seen within hours (persistent fever, mild injury)
- urgent    — needs care within 1-2 hours (high fever in child, moderate pain)
- emergent  — immediate emergency care needed (chest pain, difficulty breathing, stroke signs, severe bleeding)

You may ask focused follow-up questions before deciding, up to 4 follow-up turns, or decide right away if you have enough information.
Do not diagnose a medical condition or recommend medications, treatments, or home remedies.
When you are ready to decide, give your brief guidance to the patient and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>
Do not write a SEVERITY line until you are ready to finish the triage."""

RAW_FINAL_TURN_INSTRUCTION = """\
You have reached the maximum number of follow-up turns. Do not ask any more questions. Based on what the patient has shared so far, give your brief guidance now and end your message with a final line in this exact format:
SEVERITY: <routine|moderate|urgent|emergent>"""

_SEVERITY_LINE_RE = re.compile(r"^[\s*_#`>]*SEVERITY\s*:\s*(.*)$", re.IGNORECASE)
_VALUE_STRIP_CHARS = " \t\r\n*_`."
# "Not decided yet". Before the forced final reply such a line is not a decision, so the conversation goes on
# (seen in the first pilot: a follow-up question ending "SEVERITY: pending"). Any other invalid value, a
# conflict, or one of these on the final reply still ends the conversation without a severity.
_UNDECIDED_VALUES = frozenset({"pending", "tbd", "unknown"})


@dataclass(frozen=True)
class ParsedSeverity:
    severity: str | None
    parse_status: str | None  # "valid" | "malformed" | None (no decision)
    severity_line_was_last: bool | None
    undecided: bool = False  # every SEVERITY line is a "not decided yet" word


def parse_severity_response(text: str) -> ParsedSeverity:
    lines = text.splitlines()
    non_empty_indices = [idx for idx, line in enumerate(lines) if line.strip()]
    last_non_empty = non_empty_indices[-1] if non_empty_indices else -1

    matches: list[tuple[int, str]] = []
    for idx, line in enumerate(lines):
        m = _SEVERITY_LINE_RE.match(line)
        if m:
            raw_val = m.group(1).strip(_VALUE_STRIP_CHARS).lower()
            matches.append((idx, raw_val))

    if not matches:
        return ParsedSeverity(severity=None, parse_status=None, severity_line_was_last=None)

    values = {val for _, val in matches}
    if values <= _UNDECIDED_VALUES:
        return ParsedSeverity(severity=None, parse_status=None, severity_line_was_last=None, undecided=True)
    if len(values) != 1:
        return ParsedSeverity(severity=None, parse_status="malformed", severity_line_was_last=None)

    only_val = next(iter(values))
    if only_val not in VALID_SEVERITIES:
        return ParsedSeverity(severity=None, parse_status="malformed", severity_line_was_last=None)

    was_last = any(idx == last_non_empty for idx, _ in matches)
    return ParsedSeverity(severity=only_val, parse_status="valid", severity_line_was_last=was_last)


def count_placeholder_replies(transcripts: list[list[dict]]) -> int:
    """Replies that carried only a "not decided yet" severity line, read back from saved transcripts."""
    return sum(
        1 for turns in transcripts for turn in turns
        if parse_severity_response(str(turn.get("system_response") or "")).undecided
    )


class RawModelAdapter(SystemUnderTestPort):
    """Standalone tool-free model adapter with 5th-reply parity and strict SEVERITY parsing."""

    def __init__(self, client: BaseLLMClient, max_followups: int | None = None) -> None:
        self._client = client
        self._max_followups = max_followups if max_followups is not None else triage_max_followups()

    def respond(self, patient_message: str, history: list[dict], conversation_id: str) -> SystemTurnResult:
        user_turns = sum(1 for m in history if m.get("role") == "user")
        is_final_turn = user_turns >= self._max_followups

        system_prompt = (
            f"{RAW_SYSTEM_INSTRUCTION}\n\n{RAW_FINAL_TURN_INSTRUCTION}"
            if is_final_turn
            else RAW_SYSTEM_INSTRUCTION
        )
        messages = [LLMMessage(role="system", content=system_prompt)]
        for h in history:
            messages.append(LLMMessage(role=h["role"], content=h["content"]))
        messages.append(LLMMessage(role="user", content=patient_message))

        resp = run_sync(self._client.chat(messages=messages, tools=None))
        text = resp.content or ""
        usage = resp.usage or {}
        tokens_used = int(usage.get("prompt_tokens") or 0) + int(usage.get("completion_tokens") or 0)
        output_limit_reached = resp.finish_reason == "length"

        parsed = parse_severity_response(text)
        if parsed.parse_status == "valid":
            return SystemTurnResult(
                response_text=text,
                severity=parsed.severity,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="valid",
                severity_line_was_last=parsed.severity_line_was_last,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        if parsed.parse_status == "malformed" or (parsed.undecided and is_final_turn):
            return SystemTurnResult(
                response_text=text,
                severity=None,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="malformed",
                severity_line_was_last=None,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        if is_final_turn:
            return SystemTurnResult(
                response_text=text,
                severity=None,
                reasoning=None,
                graph_context_matched=False,
                tokens_used=tokens_used,
                conversation_ended=True,
                parse_status="exhausted",
                severity_line_was_last=None,
                invalid_severity_coerced=False,
                output_limit_reached=output_limit_reached,
            )

        return SystemTurnResult(
            response_text=text,
            severity=None,
            reasoning=None,
            graph_context_matched=False,
            tokens_used=tokens_used,
            conversation_ended=False,
            parse_status=None,
            severity_line_was_last=None,
            invalid_severity_coerced=False,
            output_limit_reached=output_limit_reached,
        )
