from scripts.symptom_eval.script_vs_source_audit import audit_case, extract_key_facts

RAW = {"case_id": "x", "scenario": "Head-on collision at 80 km/h, car in a ditch, air bag deployed. BP 160/80."}


def _script(*phrases: str) -> dict:
    return {"opening_message": "Hi", "update_message": None,
            "disclosure_items": [{"first_person_phrasing": p} for p in phrases]}


def test_extract_only_present_facts():
    f = extract_key_facts(RAW["scenario"])
    assert {"collision", "ditch", "air bag", "head-on", "80", "160"} <= set(f)
    assert "seizure" not in f


def test_omitted_collision_is_flagged():
    r = audit_case(RAW, _script("I feel stiff.", "BP was 160 over 80, about 80 sure"))
    assert r["flagged"] and "collision" in r["missing"] and "ditch" in r["missing"]


def test_complete_script_not_flagged():
    r = audit_case(RAW, _script("head-on collision, 80 km/h, ditch, air bag, BP 160 over 80"))
    assert not r["flagged"] and r["missing"] == []
