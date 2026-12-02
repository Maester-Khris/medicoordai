"""A "not decided yet" severity line is not a decision before the forced final reply. No network."""

from typing import Any

import pytest

from llm.base import BaseLLMClient, LLMResponse
from scripts.symptom_eval.raw_adapter import (
    RawModelAdapter,
    count_placeholder_replies,
    parse_severity_response,
)


class _Says(BaseLLMClient):
    def __init__(self, text: str) -> None:
        self._text = text

    @property
    def model_name(self) -> str:
        return "stub"

    async def chat(self, messages: Any, tools: Any = None, temperature: float = 0.2, stop: Any = None,
                   force_tool: Any = None) -> LLMResponse:
        return LLMResponse(content=self._text, tool_calls=None, finish_reason="stop", model="stub", usage={})


def _reply(text: str, earlier_user_turns: int) -> Any:
    history = [{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}] * earlier_user_turns
    return RawModelAdapter(_Says(text), max_followups=4).respond("ankle hurts", history, "c")


# the reply seen in the pilot, and the other two agreed words
@pytest.mark.parametrize("word", ["pending", "TBD", "**unknown**."])
@pytest.mark.parametrize("earlier_user_turns", [0, 3])
def test_a_placeholder_before_the_final_reply_keeps_the_conversation_going(word: str, earlier_user_turns: int) -> None:
    result = _reply(f"Can you bear weight on it?  \nSEVERITY: {word}", earlier_user_turns)
    assert (result.severity, result.conversation_ended, result.parse_status) == (None, False, None)


@pytest.mark.parametrize("word", ["pending", "tbd", "unknown"])
def test_a_placeholder_on_the_final_reply_is_still_a_failure(word: str) -> None:
    result = _reply(f"SEVERITY: {word}", 4)
    assert (result.severity, result.conversation_ended, result.parse_status) == (None, True, "malformed")


@pytest.mark.parametrize("text", [
    "SEVERITY: critical",  # a synonym is a decision, and an invalid one
    "SEVERITY: pending (need more information)",  # only the three words themselves
    "SEVERITY: pending\nSEVERITY: urgent",  # two different values still conflict
    "SEVERITY: pending\nSEVERITY: critical",
])
def test_every_other_invalid_line_still_ends_the_conversation(text: str) -> None:
    result = _reply(text, 0)
    assert (result.conversation_ended, result.parse_status) == (True, "malformed")


def test_two_placeholder_lines_are_still_undecided() -> None:
    assert parse_severity_response("SEVERITY: pending\nSEVERITY: tbd").parse_status is None


def test_placeholder_replies_are_counted_from_the_saved_transcript() -> None:
    transcripts = [
        [{"system_response": "How long?\nSEVERITY: pending"}, {"system_response": "SEVERITY: urgent"}],
        [{"system_response": "SEVERITY: unknown"}, {"system_response": "No line here."}],
        [{"system_response": "SEVERITY: critical"}],
    ]
    assert count_placeholder_replies(transcripts) == 2


def test_the_report_shows_the_placeholder_count_for_raw_configurations_only(tmp_path) -> None:
    from scripts.symptom_eval import t7_cli
    from tests.test_t7_review_fixes import _full_dry_run

    _full_dry_run(tmp_path)
    for arm_id in ("raw-gpt-oss", "pipeline-gpt-oss"):
        path = tmp_path / "full" / arm_id / "shard-0.jsonl"
        lines = path.read_text().splitlines()
        lines[0] = lines[0].replace('"transcript": []', '"transcript": [{"system_response": "SEVERITY: pending"}]')
        path.write_text("\n".join(lines) + "\n")
    out = tmp_path / "r.md"
    t7_cli.generate_report(str(tmp_path), str(out))
    text = out.read_text().splitlines()
    header = [c.strip() for c in next(line for line in text if line.startswith("| Arm | Done |")).strip("|").split("|")]
    for arm_id, expected in (("raw-gpt-oss", "1"), ("pipeline-gpt-oss", "n/a")):
        row = next(line for line in text if line.startswith(f"| {arm_id} |"))
        assert dict(zip(header, [c.strip() for c in row.strip("|").split("|")]))["Placeholder replies"] == expected
    assert any("changed after the first pilot" in line for line in text)
