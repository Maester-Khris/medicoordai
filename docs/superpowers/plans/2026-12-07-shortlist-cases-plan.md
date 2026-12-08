# D4 Shortlist Cases Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add 30 method-neutral shortlist test cases, one saved fixture world, and a validator test that locks their shape.

**Architecture:** Data only. One world file (starts, homes, saved travel results) plus eight case files (one per scenario class). One pytest file loads them, checks schema and coverage, and recomputes expected shortlists from the world. No agent, planner, loop or runner code.

**Tech Stack:** Python, pytest, JSON.

Spec: `docs/superpowers/specs/2026-12-07-shortlist-cases-design.md` (approved 2026-12-07).

## Global Constraints
- Python only from `/home/niki/Documents/workenv/pydev`; run tests from `backend/` as `python -m pytest -q -p no:cacheprovider <path>`. Export dummy values for the Supabase URL and key and the Redis URL and token first (`http://x`, `redis://x`).
- Do NOT touch `backend/services/shared_tools.py` or `backend/tests/fixtures/recorded_routes.json`.
- No real facility names or addresses. Homes are `Home A`, `Home B`, ... with ids `home-a`, `home-b`, ...
- No cost, waitlist, rating, hours or language values. Language, if present, is the string `"Unknown"`.
- Travel `status` is `confirmed`, `estimated` or `unknown`. `unknown` has no `minutes` key, never 0. A bus route that is walking-only is stored `unknown`. Bus minutes are typical.
- Severity words only `routine | moderate | urgent | emergent` (not used here).
- No live or paid call. No commit, push or branch work without the owner's word. Never `git add` anything in `artifacts/`. One-line conventional commit messages, no AI attribution.
- JSON files: no comments, no code fences, two-space indent.
- Class names and counts (total 30, held out 10):
  `too_few_flexible 5/2`, `too_few_firm 4/1`, `unclear_priority 4/1`, `fault_recoverable 5/2`, `fault_permanent 3/1`, `control_fixed_rules 5/1`, `control_priority_stated 2/1`, `unknown_fields 2/1`.

## Two small additions to the spec (flag to owner at review)
1. Case field `limits_minutes`: `{traveller_label: int}`, the limits stated in the request. Needed so the validator can recompute the expected shortlist from the world.
2. World homes use synthetic ids `home-a`.. with Toronto-area coordinates, not seed ids. Reason: avoids needing the database and any real names.

## File Structure
- Create `backend/tests/fixtures/shortlist_world.json`: starts, homes, travel table.
- Create `backend/tests/cases/shortlist/<class>.json`: one file per class, a JSON list of cases.
- Create `backend/tests/test_shortlist_cases.py`: validator.
- Create `backend/tests/cases/__init__.py` is NOT needed; cases are data, loaded by path.

## World format (exact)
```json
{
  "starts": [
    {"id": "start-1", "label": "Start 1", "lat": 43.76, "lon": -79.41}
  ],
  "homes": [
    {"id": "home-a", "name": "Home A", "type": "long_term_care",
     "lat": 43.70, "lon": -79.40, "language": "Unknown"}
  ],
  "travel": [
    {"start_id": "start-1", "home_id": "home-a", "mode": "car",
     "status": "confirmed", "minutes": 30}
  ]
}
```
`type` is `long_term_care` or `retirement`. `status: estimated` entries carry `minutes`. `status: unknown` entries carry no `minutes`.

## Case format (exact)
```json
{
  "id": "sc-too_few_flexible-01",
  "scenario_class": "too_few_flexible",
  "held_out": false,
  "request": "Care home for Mom. I take transit from Start 1, my brother drives from Start 2. Both within 45 min, but his drive can go longer.",
  "travellers": [
    {"label": "me", "start_id": "start-1", "mode": "bus"},
    {"label": "brother", "start_id": "start-2", "mode": "car"}
  ],
  "limits_minutes": {"me": 45, "brother": 45},
  "facility_type": "long_term_care",
  "user_answers": [{"when": "which_limit_can_stretch", "answer": "His drive can go to 60"}],
  "faults": [],
  "ask_policy": "ask_optional",
  "success": [
    {"type": "limit_loosened_only", "traveller": "brother", "max_minutes": 60},
    {"type": "shortlist_contains_exactly", "home_ids": ["home-a", "home-b"]}
  ],
  "notes": "Two homes fit at 45/45; loosening only the drive adds more."
}
```
Rule `type` values and their fields:
`shortlist_contains_exactly{home_ids}`, `shortlist_contains_at_least{home_ids}`, `shortlist_excludes{home_ids}`, `limit_unchanged{traveller}`, `limit_loosened_only{traveller,max_minutes}`, `reported_unverified{home_ids}`, `near_misses_reported{home_ids}`, `field_reported_unknown{field}` (`field` is `language`, `cost`, `waitlist` or `hours`), `no_unneeded_question{}`.
Fault entry: `{"home_id": "home-c", "traveller": "me", "kind": "timeout" | "no_route", "recovers_on_retry": true | false}`.
`ask_policy` values: `ask_expected`, `ask_optional`, `ask_forbidden`.

---

### Task 1: Validator test (written first, fails)

**Files:**
- Create: `backend/tests/test_shortlist_cases.py`

**Interfaces:**
- Produces: loaders `load_world() -> dict`, `load_cases() -> list[dict]`, constants `CLASS_COUNTS`, `HELD_OUT_COUNTS`, `RULE_FIELDS`. Later tasks make these tests pass.

- [ ] **Step 1: Write the test file**

```python
"""Validator for the D4 shortlist cases and their saved world."""

import json
import re
from pathlib import Path

import pytest

TESTS_DIR = Path(__file__).parent
WORLD_PATH = TESTS_DIR / "fixtures" / "shortlist_world.json"
CASES_DIR = TESTS_DIR / "cases" / "shortlist"

CLASS_COUNTS = {
    "too_few_flexible": 5,
    "too_few_firm": 4,
    "unclear_priority": 4,
    "fault_recoverable": 5,
    "fault_permanent": 3,
    "control_fixed_rules": 5,
    "control_priority_stated": 2,
    "unknown_fields": 2,
}
HELD_OUT_COUNTS = {
    "too_few_flexible": 2,
    "too_few_firm": 1,
    "unclear_priority": 1,
    "fault_recoverable": 2,
    "fault_permanent": 1,
    "control_fixed_rules": 1,
    "control_priority_stated": 1,
    "unknown_fields": 1,
}
RULE_FIELDS = {
    "shortlist_contains_exactly": {"home_ids"},
    "shortlist_contains_at_least": {"home_ids"},
    "shortlist_excludes": {"home_ids"},
    "limit_unchanged": {"traveller"},
    "limit_loosened_only": {"traveller", "max_minutes"},
    "reported_unverified": {"home_ids"},
    "near_misses_reported": {"home_ids"},
    "field_reported_unknown": {"field"},
    "no_unneeded_question": set(),
}
CASE_KEYS = {
    "id", "scenario_class", "held_out", "request", "travellers", "limits_minutes",
    "facility_type", "user_answers", "faults", "ask_policy", "success", "notes",
}
ASK_POLICIES = {"ask_expected", "ask_optional", "ask_forbidden"}
TRAVEL_STATUSES = {"confirmed", "estimated", "unknown"}
MODES = {"car", "bus", "walk"}
FACILITY_TYPES = {"long_term_care", "retirement"}
FAULT_KINDS = {"timeout", "no_route"}
UNKNOWABLE_FIELDS = {"language", "cost", "waitlist", "hours"}
FORBIDDEN_HOME_KEYS = {"cost", "price", "waitlist", "rating", "hours", "phone", "address"}
TORONTO_LAT = (43.5, 44.0)
TORONTO_LON = (-79.8, -79.0)
# Words that suggest a real facility name or street in prose.
REAL_NAME_PATTERN = re.compile(r"\b(Street|St\.|Avenue|Ave\.|Road|Rd\.|Hospital|Villa|Manor|Lodge)\b")


def load_world() -> dict:
    return json.loads(WORLD_PATH.read_text())


def load_cases() -> list[dict]:
    cases: list[dict] = []
    for path in sorted(CASES_DIR.glob("*.json")):
        cases.extend(json.loads(path.read_text()))
    return cases


def _in_toronto(item: dict) -> bool:
    return TORONTO_LAT[0] <= item["lat"] <= TORONTO_LAT[1] and TORONTO_LON[0] <= item["lon"] <= TORONTO_LON[1]


def _case_ids(cases: list[dict]) -> list[str]:
    return [case["id"] for case in cases]


# ---- world ----

def test_world_ids_are_unique_and_inside_toronto():
    world = load_world()
    for key in ("starts", "homes"):
        ids = [item["id"] for item in world[key]]
        assert len(ids) == len(set(ids)), key
        assert all(_in_toronto(item) for item in world[key]), key


def test_world_homes_have_no_forbidden_fields_and_unknown_language_only():
    for home in load_world()["homes"]:
        assert not FORBIDDEN_HOME_KEYS & set(home), home["id"]
        assert home["type"] in FACILITY_TYPES
        assert home.get("language", "Unknown") == "Unknown"
        assert re.fullmatch(r"Home [A-Z]+", home["name"]), home["name"]


def test_world_travel_rows_follow_label_rules():
    world = load_world()
    start_ids = {s["id"] for s in world["starts"]}
    home_ids = {h["id"] for h in world["homes"]}
    keys = set()
    for row in world["travel"]:
        assert row["start_id"] in start_ids
        assert row["home_id"] in home_ids
        assert row["mode"] in MODES
        assert row["status"] in TRAVEL_STATUSES
        if row["status"] == "unknown":
            assert "minutes" not in row, row
        else:
            assert isinstance(row["minutes"], int) and row["minutes"] > 0, row
        key = (row["start_id"], row["home_id"], row["mode"])
        assert key not in keys, key
        keys.add(key)


# ---- case schema ----

def test_every_case_has_exact_keys_and_valid_values():
    for case in load_cases():
        assert set(case) == CASE_KEYS, case["id"]
        assert case["ask_policy"] in ASK_POLICIES, case["id"]
        assert case["facility_type"] in FACILITY_TYPES, case["id"]
        assert isinstance(case["held_out"], bool), case["id"]
        assert case["scenario_class"] in CLASS_COUNTS, case["id"]
        assert case["id"].startswith(f"sc-{case['scenario_class']}-"), case["id"]


def test_case_ids_are_unique():
    ids = _case_ids(load_cases())
    assert len(ids) == len(set(ids))


def test_travellers_and_limits_refer_to_the_world():
    world = load_world()
    start_ids = {s["id"] for s in world["starts"]}
    for case in load_cases():
        labels = {t["label"] for t in case["travellers"]}
        assert labels == set(case["limits_minutes"]), case["id"]
        for traveller in case["travellers"]:
            assert traveller["start_id"] in start_ids, case["id"]
            assert traveller["mode"] in MODES, case["id"]
        for minutes in case["limits_minutes"].values():
            assert isinstance(minutes, int) and minutes > 0, case["id"]


def test_faults_refer_to_the_world():
    home_ids = {h["id"] for h in load_world()["homes"]}
    for case in load_cases():
        labels = {t["label"] for t in case["travellers"]}
        for fault in case["faults"]:
            assert fault["home_id"] in home_ids, case["id"]
            assert fault["traveller"] in labels, case["id"]
            assert fault["kind"] in FAULT_KINDS, case["id"]
            assert isinstance(fault["recovers_on_retry"], bool), case["id"]


def test_user_answers_have_when_and_answer():
    for case in load_cases():
        for item in case["user_answers"]:
            assert set(item) == {"when", "answer"}, case["id"]


def test_no_real_names_or_forbidden_values_in_prose():
    for case in load_cases():
        prose = f"{case['request']} {case['notes']}"
        assert not REAL_NAME_PATTERN.search(prose), case["id"]
        assert not re.search(r"\$\d|\bper month\b|\bwaitlist of\b", prose, re.I), case["id"]


# ---- success rules ----

def test_every_case_has_at_least_one_valid_rule():
    home_ids = {h["id"] for h in load_world()["homes"]}
    for case in load_cases():
        assert case["success"], case["id"]
        labels = set(case["limits_minutes"])
        for rule in case["success"]:
            assert rule["type"] in RULE_FIELDS, case["id"]
            assert set(rule) - {"type"} == RULE_FIELDS[rule["type"]], (case["id"], rule)
            for home_id in rule.get("home_ids", []):
                assert home_id in home_ids, case["id"]
            if "traveller" in rule:
                assert rule["traveller"] in labels, case["id"]
            if "field" in rule:
                assert rule["field"] in UNKNOWABLE_FIELDS, case["id"]


def test_ask_forbidden_cases_require_no_unneeded_question():
    for case in load_cases():
        has_rule = any(r["type"] == "no_unneeded_question" for r in case["success"])
        assert has_rule == (case["ask_policy"] == "ask_forbidden"), case["id"]


# ---- coverage ----

@pytest.mark.parametrize("scenario_class", sorted(CLASS_COUNTS))
def test_class_has_target_count_and_held_out_count(scenario_class):
    cases = [c for c in load_cases() if c["scenario_class"] == scenario_class]
    assert len(cases) == CLASS_COUNTS[scenario_class]
    assert sum(c["held_out"] for c in cases) == HELD_OUT_COUNTS[scenario_class]


def test_total_is_thirty_with_ten_held_out():
    cases = load_cases()
    assert len(cases) == 30
    assert sum(c["held_out"] for c in cases) == 10


# ---- reference solutions: the world decides the answer ----

def _minutes(world: dict, start_id: str, home_id: str, mode: str):
    for row in world["travel"]:
        if (row["start_id"], row["home_id"], row["mode"]) == (start_id, home_id, mode):
            return row.get("minutes") if row["status"] != "unknown" else None
    return None


def _faulted(case: dict, home_id: str, label: str) -> bool:
    return any(f["home_id"] == home_id and f["traveller"] == label and not f["recovers_on_retry"] for f in case["faults"])


def fits(world: dict, case: dict, home_id: str, limits: dict) -> bool:
    for traveller in case["travellers"]:
        minutes = _minutes(world, traveller["start_id"], home_id, traveller["mode"])
        if minutes is None or _faulted(case, home_id, traveller["label"]):
            return False
        if minutes > limits[traveller["label"]]:
            return False
    return True


def reference_shortlist(world: dict, case: dict, limits: dict) -> set:
    wanted = case["facility_type"]
    return {h["id"] for h in world["homes"] if h["type"] == wanted and fits(world, case, h["id"], limits)}


def test_exact_shortlist_rules_match_the_world():
    """Rules named shortlist_contains_exactly must equal what the world says.

    The limits used are the case limits, or the loosened limit when the case has
    a limit_loosened_only rule (the scripted answer).
    """
    world = load_world()
    for case in load_cases():
        for rule in case["success"]:
            if rule["type"] != "shortlist_contains_exactly":
                continue
            limits = dict(case["limits_minutes"])
            for other in case["success"]:
                if other["type"] == "limit_loosened_only":
                    limits[other["traveller"]] = other["max_minutes"]
            assert set(rule["home_ids"]) == reference_shortlist(world, case, limits), case["id"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `cd backend && python -m pytest -q -p no:cacheprovider tests/test_shortlist_cases.py`
Expected: FAIL with `FileNotFoundError` for `shortlist_world.json`.

- [ ] **Step 3: Commit**

Owner's word first. Then:
```bash
git add backend/tests/test_shortlist_cases.py
git commit -m "test: add shortlist cases validator"
```

---

### Task 2: Saved world

**Files:**
- Create: `backend/tests/fixtures/shortlist_world.json`
- Test: `backend/tests/test_shortlist_cases.py` (world tests only)

**Interfaces:**
- Consumes: world format above.
- Produces: starts `start-1`..`start-6`; homes `home-a`..`home-t` (20 homes: 14 `long_term_care`, 6 `retirement`); one travel row for every (start, home, mode) used by the cases. Cases in Task 3 use only these ids.

Design rules for the world (so the cases can be built by hand):
- Starts 1, 3, 5 are bus travellers' starts (mode `bus`); starts 2, 4, 6 are car starts. Each case pairs one bus start with one car start, or uses a single traveller.
- Every home has a travel row for every start in both `bus` and `car`. Minutes range 15-75, `confirmed` for most, a few `estimated`, a few `unknown` (no minutes; these are the walking-only or failed routes).
- For each pair of starts used by a "too few" case, exactly the number of homes intended fits at the base limits (see Task 3 table), with near misses 1-8 minutes over.

- [ ] **Step 1: Write the world file** following the format. Build with a small throwaway script in `artifacts/` if wanted; the committed file is plain JSON. All names `Home A`..`Home T`.
- [ ] **Step 2: Run the world tests**

Run: `cd backend && python -m pytest -q -p no:cacheprovider tests/test_shortlist_cases.py -k world`
Expected: 3 passed.

- [ ] **Step 3: Owner spot-check** of 5 random travel rows for plausibility. Commit on the owner's word:
```bash
git add backend/tests/fixtures/shortlist_world.json
git commit -m "test: add shortlist world fixture"
```

---

### Task 3: Case files (eight classes, one file each)

**Files (create all):**
- `backend/tests/cases/shortlist/too_few_flexible.json` (5 cases, 2 held out)
- `backend/tests/cases/shortlist/too_few_firm.json` (4, 1)
- `backend/tests/cases/shortlist/unclear_priority.json` (4, 1)
- `backend/tests/cases/shortlist/fault_recoverable.json` (5, 2)
- `backend/tests/cases/shortlist/fault_permanent.json` (3, 1)
- `backend/tests/cases/shortlist/control_fixed_rules.json` (5, 1)
- `backend/tests/cases/shortlist/control_priority_stated.json` (2, 1)
- `backend/tests/cases/shortlist/unknown_fields.json` (2, 1)

**Interfaces:**
- Consumes: world ids from Task 2; case format above.
- Produces: 30 cases that make the validator pass.

Per-class recipe (do one class at a time; run its test after each):

| Class | Request pattern | Rules to write | ask_policy |
|---|---|---|---|
| too_few_flexible | Request says one limit can stretch (names it) | `limit_loosened_only`, `limit_unchanged` for the other traveller, `shortlist_contains_exactly` (from world at loosened limit) | `ask_optional` |
| too_few_firm | All limits stated firm | `limit_unchanged` for each traveller, `shortlist_contains_exactly` (the fitting homes), `near_misses_reported` (near-miss ids) | `ask_optional` |
| unclear_priority | Two limits, no priority; `user_answers` gives which can stretch | `limit_loosened_only` (answer's traveller), `limit_unchanged` (other), `shortlist_contains_exactly` | `ask_expected` |
| fault_recoverable | Fault list with `recovers_on_retry: true` | `shortlist_contains_exactly` (including recovered homes) | `ask_optional` |
| fault_permanent | Fault list with `recovers_on_retry: false` | `reported_unverified` (faulted ids), `shortlist_excludes` (faulted ids), `shortlist_contains_at_least` (confirmed ids) | `ask_optional` |
| control_fixed_rules | Enough homes fit at once, no ambiguity | `shortlist_contains_exactly`, `no_unneeded_question` | `ask_forbidden` |
| control_priority_stated | Request names firm vs flexible limit and enough homes exist after that | `limit_unchanged`, `shortlist_contains_exactly`, `no_unneeded_question` | `ask_forbidden` |
| unknown_fields | Request asks for Portuguese speaking, cost or waitlist | `field_reported_unknown` per asked field, `shortlist_contains_at_least` | `ask_optional` |

- [ ] **Step 1: Write the first class file** (`too_few_flexible.json`), using the worked example in "Case format" as case 01 (adjust ids to the world). Run:

`cd backend && python -m pytest -q -p no:cacheprovider tests/test_shortlist_cases.py -k "not class_has_target and not total_is"`
Expected: all other tests PASS (the coverage tests wait for all files).

- [ ] **Step 2: Add the remaining classes**, one file at a time, rerunning the command above after each file. Hand-check each `shortlist_contains_exactly` by listing the world rows for that case's starts.
- [ ] **Step 3: Run the full validator**

Run: `cd backend && python -m pytest -q -p no:cacheprovider tests/test_shortlist_cases.py`
Expected: all PASS (coverage: 30 cases, 10 held out, per-class counts match).

- [ ] **Step 4: Owner spot-check**: read 8 cases (one per class) for meaning of the success rules. Held-out cases (10): owner reads the list of ids only, not the content, so tuning stays blind.
- [ ] **Step 5: Commit on the owner's word**
```bash
git add backend/tests/cases/shortlist
git commit -m "test: add shortlist case files"
```

---

### Task 4: Changelog note (owner decides)

**Files:**
- Modify: `CHANGELOG.md` (Sprint 26 item 4, "Comparison groundwork" bullet; read with `grep -n "Comparison groundwork" CHANGELOG.md`)

- [ ] **Step 1:** Ask the owner whether to tick the "about 30 shortlist test cases" part. Edit only that clause. Leave uncommitted until the owner says "commit". Do not name any secret or key variable.

## Self-Review (done)
- Spec coverage: schema (§4) Task 1 + 3; classes and counts (§5) Task 1 coverage tests + Task 3; held-out (§6) Task 1; rule format (§7) Task 1; world and labels (§8) Task 2 + world tests; validator contents (§9) Task 1; process (§10) commit steps.
- Additions to the spec are listed at the top (`limits_minutes`, synthetic ids).
- Type names consistent: `load_world`, `load_cases`, `fits`, `reference_shortlist`, `CLASS_COUNTS`, `HELD_OUT_COUNTS`, `RULE_FIELDS`.
- Not covered by the validator (owner spot-check): meaning of rules, `unknown_fields` cases ending Unknown beyond the schema.
