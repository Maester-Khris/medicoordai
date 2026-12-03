import pytest

from services.red_flags import RED_FLAG_PATTERNS
from services.triage_state import (
    SAFE_FAILURE_LINE,
    UNIVERSAL_QUESTIONS,
    VerifiedFact,
    apply_cap_floor,
    decide,
    missing_items,
    required_items,
    verify_facts,
)

DATA = [
    {
        "nacrs_code": "T01",
        "red_flags": [
            {"ctas_level": 3, "followup_question": "Q3?"},
            {"ctas_level": 1, "followup_question": "Q1?"},
            {"ctas_level": 2, "followup_question": "Q2?"},
            {"ctas_level": 2, "followup_question": "Q2?"},
        ],
    }
]


def test_required_items_universal_first_then_complaint_by_ctas_level():
    items = required_items("T01", DATA)
    ids = [i.item_id for i in items]
    assert ids[:8] == [f"u:{c}" for c in RED_FLAG_PATTERNS]
    assert ids[8:] == ["c:T01:0", "c:T01:1", "c:T01:2"]
    assert [i.question for i in items[8:]] == ["Q1?", "Q2?", "Q3?"]
    assert [i.ctas_level for i in items[8:]] == [1, 2, 3]
    assert all(i.source == "universal" for i in items[:8])


def test_real_data_file_gives_complaint_items():
    items = required_items("003")
    assert len(items) > 8 and items[8].item_id.startswith("c:003:")


@pytest.mark.parametrize("code", ["zzz", None, ""])
def test_unknown_or_empty_complaint_gives_universal_only(code):
    items = required_items(code, DATA)
    assert len(items) == 8 and all(i.item_id.startswith("u:") for i in items)


def test_universal_questions_one_per_category_one_question_mark():
    assert set(UNIVERSAL_QUESTIONS) == set(RED_FLAG_PATTERNS)
    assert all(q.count("?") == 1 for q in UNIVERSAL_QUESTIONS.values())


def _report(*facts):
    return {"complaint_code": "T01", "facts": list(facts), "asking": ""}


def test_verify_accepts_quote_found_in_patient_text():
    known = verify_facts(
        _report({"item_id": "u:choking", "status": "answered", "quote": "I DIDN’T  choke"}),
        ["Well, I didn't choke at all"],
    )
    assert known["u:choking"] == VerifiedFact("u:choking", "answered", "I DIDN’T  choke", "quote")


def test_verify_rejects_quote_not_in_patient_text_even_if_in_assistant_text():
    # only patient_texts are passed in; a quote that exists only in the assistant's turn is absent
    assistant = "Are you having trouble breathing?"
    known = verify_facts(
        _report({"item_id": "u:breathing", "status": "answered", "quote": "trouble breathing"}),
        ["my head hurts"],
    )
    assert known == {} and "trouble breathing" in assistant


@pytest.mark.parametrize("bad", [
    None,
    "text",
    42,
    ["x", 1, None],
    {"facts": "nope"},
    {"facts": [{"item_id": "u:choking", "status": "answered"}]},
    {"facts": [{"item_id": "nope", "status": "answered", "quote": "head"}]},
    {"facts": [{"item_id": "u:choking", "status": "maybe", "quote": "head"}]},
    {"facts": [{"item_id": "u:choking", "status": "answered", "quote": ""}]},
    {"facts": [{"item_id": ["u:choking"], "status": "answered", "quote": "head"}]},
    {"facts": [{"item_id": "u:choking", "status": "answered", "quote": 5}]},
])
def test_verify_ignores_malformed_reports(bad):
    assert verify_facts(bad, ["my head hurts"]) == {}


def test_verify_duplicate_ids_first_valid_wins():
    known = verify_facts(
        _report(
            {"item_id": "u:choking", "status": "answered", "quote": "not present"},
            {"item_id": "u:choking", "status": "answered", "quote": "head"},
            {"item_id": "u:choking", "status": "declined", "quote": "hurts"},
        ),
        ["my head hurts"],
    )
    assert known["u:choking"].quote == "head" and known["u:choking"].status == "answered"


def test_verify_accepts_bare_facts_list():
    known = verify_facts([{"item_id": "u:choking", "status": "answered", "quote": "head"}], ["my head"])
    assert "u:choking" in known


def test_regex_categories_mark_universal_items_answered_without_quote():
    known = verify_facts(None, ["chest pain"], regex_categories=["chest_pain", "not_a_category"])
    assert known == {"u:chest_pain": VerifiedFact("u:chest_pain", "answered", None, "regex")}


def test_declined_needs_quote_too():
    ok = verify_facts(_report({"item_id": "u:seizure", "status": "declined", "quote": "rather not say"}), ["I'd rather not say"])
    no = verify_facts(_report({"item_id": "u:seizure", "status": "declined", "quote": "rather not say"}), ["hello"])
    assert ok["u:seizure"].status == "declined" and no == {}


def test_missing_items_keeps_order_and_drops_known():
    items = required_items(None)
    known = verify_facts(None, ["x"], regex_categories=[items[0].item_id[2:]])
    assert missing_items(items, known) == items[1:]


def test_decide_covered_classifies_on_turn_one():
    d = decide((), user_turns=1, max_followups=4, token_capped=False)
    assert d.action == "classify" and d.next_item is None and d.missing == ()


def test_decide_asks_next_missing_in_order():
    miss = required_items(None)[:3]
    d = decide(miss, user_turns=1, max_followups=4, token_capped=False)
    assert d.action == "ask" and d.next_item == miss[0] and d.missing == miss


def test_decide_at_cap_with_gaps():
    miss = required_items(None)[:2]
    d = decide(miss, user_turns=4, max_followups=4, token_capped=False)
    assert d.action == "classify_with_gaps" and d.missing == miss
    assert decide((), user_turns=4, max_followups=4, token_capped=False).action == "classify"


def test_decide_token_cap_with_gaps():
    miss = required_items(None)[:2]
    assert decide(miss, user_turns=1, max_followups=4, token_capped=True).action == "classify_with_gaps"


def test_apply_cap_floor():
    assert apply_cap_floor("routine", 2) == "moderate"
    for s in ("moderate", "urgent", "emergent"):
        assert apply_cap_floor(s, 3) == s
    for s in ("routine", "moderate", "urgent", "emergent"):
        assert apply_cap_floor(s, 0) == s
    assert apply_cap_floor("critical", 2) == "critical"


def test_safe_failure_line_ends_with_911_line():
    assert SAFE_FAILURE_LINE.endswith("If this is an emergency, call 911. For other health help, call 211.")
