import pytest

from services.red_flags import RED_FLAG_PATTERNS
from services.triage_state import (
    RequiredItem,
    BASIC_IDS,
    SAFE_FAILURE_LINE,
    SCREEN_ID,
    SCREEN_QUESTION,
    UNIVERSAL_QUESTIONS,
    VerifiedFact,
    apply_cap_floor,
    auto_decline_screen,
    decide,
    missing_items,
    required_items,
    unconfirmed_items,
    unconfirmed_note,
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
    assert ids[11:] == ["c:T01:0", "c:T01:1", "c:T01:2", "m:probe"]  # the model-worded probe is always last
    assert [i.question for i in items[11:-1]] == ["Q1?", "Q2?", "Q3?"]
    assert [i.ctas_level for i in items[11:-1]] == [1, 2, 3]
    assert all(i.source == "universal" for i in items[:8])


def test_real_data_file_gives_complaint_items():
    items = required_items("003")
    assert len(items) > 11 and items[11].item_id.startswith("c:003:")


@pytest.mark.parametrize("code", ["zzz", None, ""])
def test_unknown_or_empty_complaint_gives_universal_only(code):
    items = required_items(code, DATA)
    assert len(items) == 12 and items[-1].item_id == "m:probe" and {i.source for i in items[:11]} == {"universal", "basic"}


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
    miss = required_items("003")[11:14]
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


def _universal(n=8):
    return required_items(None)[:n]


def _complaint(level):
    return RequiredItem("c:T01:0", "Q?", "complaint", level)


def test_apply_cap_floor_routine_becomes_moderate_only_with_something_unconfirmed():
    assert apply_cap_floor("routine", (_complaint(3),)) == "moderate"
    assert apply_cap_floor("routine", ()) == "routine"


def test_apply_cap_floor_moderate_becomes_urgent_for_a_life_threat_item():
    assert apply_cap_floor("moderate", _universal(1)) == "urgent"
    assert apply_cap_floor("moderate", (_complaint(1),)) == "urgent"
    assert apply_cap_floor("moderate", (_complaint(2),)) == "moderate"
    assert apply_cap_floor("moderate", ()) == "moderate"


def test_apply_cap_floor_never_lowers_and_never_reaches_emergent_from_a_gap():
    for s in ("urgent", "emergent"):
        assert apply_cap_floor(s, _universal()) == s
    for s in ("routine", "moderate"):
        assert apply_cap_floor(s, _universal()) != "emergent"
    assert apply_cap_floor("critical", _universal()) == "critical"


def test_the_first_question_is_one_grouped_screen_for_all_universal_items():
    d = decide(_universal(), user_turns=0, max_followups=5, token_capped=False)
    assert d.next_item.item_id == SCREEN_ID and d.next_item.question == SCREEN_QUESTION
    assert SCREEN_QUESTION.count("?") == 1
    for words in ("chest", "breathing", "face", "bleeding", "seizure", "chok", "swelling"):
        assert words in SCREEN_QUESTION.lower()


def test_screen_question_reads_the_same_for_a_patient_and_a_bystander():
    import re
    assert not re.search(r"\b(you|your|he|she|his|her|they|their)\b", SCREEN_QUESTION.lower())


def test_a_verified_screen_fact_clears_every_universal_item_not_already_known():
    known = verify_facts(
        _report({"item_id": SCREEN_ID, "status": "answered", "quote": "no, none of that"}),
        ["no, none of that"], regex_categories=["breathing"],
    )
    assert set(known) == {f"u:{c}" for c in RED_FLAG_PATTERNS}
    assert known["u:breathing"].basis == "regex"  # the named sign keeps its own evidence
    assert known["u:seizure"].status == "answered"


def test_a_screen_fact_with_a_quote_not_in_the_patient_text_clears_nothing():
    assert verify_facts(_report({"item_id": SCREEN_ID, "status": "answered", "quote": "nope"}), ["my head hurts"]) == {}


def test_not_sure_on_the_screen_declines_all_eight():
    known = verify_facts(_report({"item_id": SCREEN_ID, "status": "declined", "quote": "not sure"}), ["not sure"])
    assert {f.status for f in known.values()} == {"declined"} and len(known) == 8


def test_auto_decline_fills_only_what_is_unknown_and_marks_it_declined():
    required = required_items(None)
    known = verify_facts(None, ["chest pain"], regex_categories=["chest_pain"])
    out = auto_decline_screen(known, required)
    assert out["u:chest_pain"].status == "answered"
    assert all(out[f"u:{c}"].status == "declined" for c in RED_FLAG_PATTERNS if c != "chest_pain")
    assert all(f.basis == "asked" for k, f in out.items() if k != "u:chest_pain")


def test_unconfirmed_items_are_missing_plus_declined():
    required = required_items("003")
    known = verify_facts(_report({"item_id": SCREEN_ID, "status": "declined", "quote": "not sure"}), ["not sure"])
    ids = [i.item_id for i in unconfirmed_items(required, known)]
    assert ids[:8] == [f"u:{c}" for c in RED_FLAG_PATTERNS] and all(i.startswith("c:003:") for i in ids[8:-1]) and ids[-1] == "m:probe"  # basics are not unconfirmed


def test_unconfirmed_note_names_the_signs_in_plain_words_and_ends_without_the_911_line():
    note = unconfirmed_note(_universal(3))
    assert "chest" in note.lower() and "breathing" in note.lower()
    assert "911" not in note and "u:" not in note


def test_safe_failure_line_ends_with_911_line():
    assert SAFE_FAILURE_LINE.endswith("If this is an emergency, call 911. For other health help, call 211.")


# ---- basics: who/age, duration and trend, how bad -------------------------------------------------

def _basics(*known_ids):
    known = {i: VerifiedFact(i, "answered", "q", "quote") for i in known_ids}
    return missing_items(required_items(None), known)


def test_three_basic_items_follow_the_universal_ones_and_are_not_safety_items():
    items = required_items("T01", DATA)
    assert [i.item_id for i in items[8:11]] == list(BASIC_IDS) == ["b:who", "b:duration", "b:severity"]
    assert all(i.source == "basic" and i.ctas_level is None for i in items[8:11])
    assert items[11].item_id.startswith("c:")


def test_the_first_question_is_the_screen_plus_every_missing_basic_in_one_question_mark():
    d = decide(_basics(), user_turns=0, max_followups=5, token_capped=False)
    q = d.next_item.question
    assert q.startswith(SCREEN_QUESTION) and q.count("?") == 1
    for words in ("who", "how old", "how long", "worse", "how bad"):
        assert words in q.lower(), words


def test_a_basic_the_patient_already_answered_is_not_asked_again():
    q = decide(_basics("b:who", "b:duration"), user_turns=0, max_followups=5, token_capped=False).next_item.question
    assert "how old" not in q.lower() and "how long" not in q.lower() and "how bad" in q.lower()


def test_when_only_basics_are_missing_the_screen_is_not_repeated():
    known = {f"u:{c}": VerifiedFact(f"u:{c}", "answered", "no", "quote") for c in RED_FLAG_PATTERNS}
    missing = missing_items(required_items(None), known)
    q = decide(missing, user_turns=1, max_followups=5, token_capped=False).next_item.question
    assert SCREEN_QUESTION not in q and "how long" in q.lower() and "?" in q


def test_a_verified_quote_answers_a_basic():
    known = verify_facts(_report({"item_id": "b:duration", "status": "answered", "quote": "three days"}), ["three days now"])
    assert known["b:duration"].basis == "quote"


def test_auto_decline_after_the_grouped_question_covers_the_basics_too():
    out = auto_decline_screen({}, required_items(None))
    assert all(out[i].status == "declined" for i in BASIC_IDS)


def test_a_declined_basic_is_not_an_unconfirmed_safety_item():
    required = required_items(None)
    known = auto_decline_screen({}, required)
    assert {i.item_id for i in unconfirmed_items(required, known)} == {*(f"u:{c}" for c in RED_FLAG_PATTERNS), "m:probe"}
    covered = {k: v for k, v in known.items() if k.startswith("b:")}
    assert [i.item_id for i in unconfirmed_items(required_items(None)[8:], covered)] == ["m:probe"]
