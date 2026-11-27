import hashlib
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../.."))

from services.ctas_elements import Element, all_elements, candidates_for, element_page

# The closed set of CTAS element ids is frozen. Ids are positional (an indicator is
# `<nacrs_code>.<1-based position in that complaint's red_flags>`), so reordering or editing
# symptom_triage_data.json would silently re-point every stored id. If this fails after a
# deliberate data change, update the constant on purpose and say so in the commit.
SNAPSHOT_SHA256 = "05d5b08b9b93eb995631113692aaf95a37a24c2b875923d1f872bdc160764244"


def _snapshot_lines() -> list[str]:
    lines = []
    for el in all_elements().values():
        if el.kind == "complaint":
            lines.append(f"{el.id}||")
        else:
            lines.append(f"{el.id}|{el.indicator}|{el.ctas_level}")
    return sorted(lines)


def test_the_set_is_165_complaints_and_591_indicators() -> None:
    kinds = [el.kind for el in all_elements().values()]
    assert kinds.count("complaint") == 165
    assert kinds.count("indicator") == 591


def test_ids_are_nacrs_code_and_nacrs_code_dot_position() -> None:
    elements = all_elements()
    assert elements["003"].kind == "complaint"
    assert elements["003"].complaint_name.startswith("Chest pain (cardiac")
    first = elements["003.1"]
    assert first.kind == "indicator"
    assert first.indicator == "Shock"
    assert first.complaint_id == "003"


def test_the_id_snapshot_is_frozen() -> None:
    digest = hashlib.sha256("\n".join(_snapshot_lines()).encode()).hexdigest()
    assert digest == SNAPSHOT_SHA256, "the CTAS element ids changed: update SNAPSHOT_SHA256 only on purpose"


def test_candidates_for_a_chest_pain_message_start_with_the_complaint() -> None:
    found = candidates_for(["I have cardiac chest pain and feel faint"])
    assert found, "a cardiac chest pain message should match a complaint"
    assert isinstance(found[0], Element)
    assert found[0].kind == "complaint"
    assert all(el.complaint_id == found[0].complaint_id for el in found)
    assert len(found) <= 20


def test_no_match_gives_no_candidates() -> None:
    assert candidates_for(["hello there"]) == []


def test_a_crash_does_not_offer_rash() -> None:
    assert candidates_for(["She's out cold after a car crash."]) == []


def test_a_real_rash_still_offers_rash() -> None:
    assert candidates_for(["I have a skin rash on my arm"])[0].id == "708"


def test_police_does_not_offer_lice() -> None:
    assert candidates_for(["the police came"]) == []


def test_a_punctuated_complaint_still_matches() -> None:
    assert candidates_for(["cardiac chest pain"])[0].id == "003"


def test_plural_wording_still_offers_the_complaint() -> None:
    for text, code in [("I've had headaches for three days", "404"), ("my kid has seizures", "405")]:
        assert candidates_for([text])[0].id == code, text


def test_a_false_substring_hit_does_not_hide_a_real_complaint() -> None:
    # plain "chest pain" is no alias of any complaint (known matcher gap); "cardiac chest pain" is
    found = candidates_for(["car crash and now cardiac chest pain"])
    assert found and found[0].id == "003"


def test_every_page_entry_is_a_real_element_with_a_sane_page() -> None:
    import json
    from pathlib import Path

    raw = json.loads(
        (Path(__file__).resolve().parents[2] / "triage" / "resources" / "ctas_element_pages.json").read_text()
    )
    assert len(raw["source_sha256"]) == 64
    elements = all_elements()
    assert raw["pages"], "the page map must not be empty"
    for element_id, entry in raw["pages"].items():
        assert element_id in elements
        assert 1 <= entry["pdf_page"] <= 79


def test_a_cot_complaint_has_no_page_and_an_element_without_an_entry_returns_none() -> None:
    cot = [el for el in all_elements().values() if el.kind == "complaint" and el.source.startswith("CTAS COT")]
    assert len(cot) == 8
    assert all(element_page(el.id) is None for el in cot)
    assert element_page("999.9") is None


def test_a_linked_element_has_a_page_url_and_a_truthful_label() -> None:
    linked = [el.id for el in all_elements().values() if element_page(el.id) is not None]
    assert linked, "at least some elements must be linked"
    page = element_page(linked[0])
    assert page is not None
    assert page.url.startswith("https://ctas-phctas.ca/wp-content/uploads/2018/05/participant_manual_v2.5b_november_2013_0.pdf#page=")
    assert page.label.startswith("CTAS Participant Manual v2.5b, page ")
    assert page.label.endswith(" of the PDF")
