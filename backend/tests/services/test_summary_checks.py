import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services.summary_checks import (
    FAILED_CHECKS,
    CheckResult,
    ModelOutput,
    RawPair,
    VerifiedPair,
    parse_output,
    verify,
)

TEXTS = ["I have chest pain that started an hour ago", "it gets worse when I walk and I feel faint"]
VALID = {"003", "003.1", "003.2", "004.1"}
OFFERED = {"003", "003.1", "003.2"}


def _out(*quotes: str, element: str = "003.1", severity: str = "urgent") -> ModelOutput:
    return ModelOutput(evidence=[RawPair(quote=q, element_id=element) for q in quotes], severity=severity)


def _verify(output: ModelOutput, texts: list[str] = TEXTS, severity: str = "urgent",
            floor_active: bool = False, offered: set[str] = OFFERED) -> CheckResult:
    return verify(output, texts, VALID, offered, severity, floor_active)


def _failed(result: CheckResult, name: str) -> None:
    assert result.ok is False
    assert result.failed_check == name
    assert result.pairs == ()


def test_the_happy_path_returns_the_patients_own_words() -> None:
    result = _verify(_out("chest pain that started an hour ago"))
    assert result.ok is True and result.failed_check is None
    assert result.pairs == (VerifiedPair(element_id="003.1", quote="chest pain that started an hour ago"),)


def test_an_output_with_no_evidence_is_ok_and_empty() -> None:
    result = _verify(_out())
    assert result.ok is True and result.pairs == ()


def test_a_quote_not_in_the_conversation_fails() -> None:
    _failed(_verify(_out("my leg hurts a lot")), "quote_not_found")


def test_a_quote_that_only_the_assistant_said_fails() -> None:
    # the function is given the patient's messages only, so an assistant question cannot verify
    _failed(_verify(_out("are you short of breath")), "quote_not_found")


def test_a_quote_spanning_two_patient_messages_fails() -> None:
    _failed(_verify(_out("started an hour ago it gets worse when")), "quote_not_found")


def test_a_two_word_quote_is_too_short() -> None:
    _failed(_verify(_out("chest pain")), "quote_size")


def test_a_twenty_six_word_quote_is_too_long() -> None:
    long_text = " ".join(f"word{i}" for i in range(26))
    _failed(_verify(_out(long_text), texts=[long_text]), "quote_size")


def test_more_than_three_pairs_fail() -> None:
    quotes = ("chest pain that", "started an hour", "gets worse when", "I feel faint")
    _failed(_verify(_out(*quotes)), "too_many_pairs")


def test_a_duplicate_quote_fails() -> None:
    _failed(_verify(_out("chest pain that started", "chest pain that started")), "duplicate_quote")


def test_a_quote_with_a_markup_tag_fails() -> None:
    texts = ["please see <b>this</b> now please"]
    _failed(_verify(_out("see <b>this</b> now"), texts=texts), "markup_or_url")


def test_a_quote_with_a_url_fails() -> None:
    texts = ["look at https://x.y/a please now"]
    _failed(_verify(_out("at https://x.y/a please"), texts=texts), "markup_or_url")


def test_an_id_outside_the_closed_set_fails() -> None:
    _failed(_verify(_out("chest pain that started", element="999.9")), "id_not_in_set")


def test_a_real_id_that_was_not_offered_fails() -> None:
    _failed(_verify(_out("chest pain that started", element="004.1")), "id_not_offered")


def test_a_severity_that_differs_from_the_classifier_fails() -> None:
    _failed(_verify(_out("chest pain that started", severity="moderate"), severity="urgent"), "severity_mismatch")


def test_a_decided_severity_below_the_floor_fails_even_when_the_model_agrees() -> None:
    result = _verify(_out("chest pain that started", severity="moderate"), severity="moderate", floor_active=True)
    _failed(result, "below_floor")


def test_an_emergent_decision_with_the_floor_active_passes() -> None:
    result = _verify(_out("chest pain that started", severity="emergent"), severity="emergent", floor_active=True)
    assert result.ok is True


def test_curly_quotes_dash_and_spacing_still_verify_and_return_the_original_slice() -> None:
    texts = ["I’m  having chest pain – bad"]
    result = _verify(_out("i'm having chest pain - bad"), texts=texts)
    assert result.ok is True
    assert result.pairs[0].quote == "I’m  having chest pain – bad"


def test_a_quote_cannot_start_or_end_in_the_middle_of_a_word() -> None:
    _failed(_verify(_out("hest pain that started")), "quote_not_found")
    _failed(_verify(_out("chest pain that start")), "quote_not_found")


def test_a_quote_that_occurs_twice_returns_the_first_occurrence() -> None:
    texts = ["Chest hurts a lot. then CHEST HURTS A LOT"]
    result = _verify(_out("chest hurts a lot"), texts=texts)
    assert result.ok is True
    assert result.pairs[0].quote == "Chest hurts a lot"


def test_extra_fields_and_a_canary_never_reach_the_result() -> None:
    raw = (
        '{"evidence":[{"quote":"chest pain that started","element_id":"003.1","why":"CANARY-1"}],'
        '"severity":"urgent","note":"CANARY-2"}'
    )
    parsed = parse_output(raw)
    assert parsed is not None
    result = _verify(parsed)
    assert result.ok is True
    assert "CANARY" not in repr(result)


def test_parse_output_rejects_what_is_not_a_json_object() -> None:
    assert parse_output("") is None
    assert parse_output("The patient has chest pain.") is None
    assert parse_output('[{"quote":"a b c","element_id":"003"}]') is None
    assert parse_output('{"severity":"urgent"}') is None  # evidence is required


def test_parse_output_tolerates_a_code_fence() -> None:
    parsed = parse_output('```json\n{"evidence":[],"severity":"urgent"}\n```')
    assert parsed is not None and parsed.severity == "urgent"


def test_the_failed_check_names_are_the_closed_list() -> None:
    assert set(FAILED_CHECKS) == {
        "unparseable", "oversize", "quote_not_found", "quote_size", "too_many_pairs", "duplicate_quote",
        "markup_or_url", "id_not_in_set", "id_not_offered", "severity_mismatch", "below_floor",
    }
