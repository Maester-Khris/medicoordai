# D4 Shortlist test cases: design

Date: 2026-12-07 · Sprint 26 item 4 (comparison groundwork) · Status: approved; grading rules (7a) added after the 2026-12-07 spot-check

## 1. Intent
About 30 shortlist test cases with end-state success rules, written before any loop code. Run later through plan-and-run (Sprint 26 baseline: model plans once, code runs it) and the Sprint 27 loop (model sees each result and adapts), plus the D6 simple arms. Goal: see where the loop does better on the family's end goal and on intermediate results. Plan-and-run is the baseline on purpose. Map navigation is not turned into a loop in Sprint 26.

## 2. Goals and non-goals
Goals:
- Method-neutral cases that any method can be run against.
- Cases plan-and-run cannot answer up front, plus controls where fixed rules suffice or asking is wrong.
- Test both directions for ask, retry, stop and loosen.
- Repeatable: saved world, no live calls.

Non-goals:
- No agent, planner, loop or runner code in D4 (cases, fixture, validator only).
- No headline percentage, no significance claim.
- No real facility names or addresses in prose; examples use "Home A, Home B".
- No cost, waitlist, rating, language or hours values anywhere (they end as "Unknown").
- No live or paid call. No change to `backend/services/shared_tools.py` or `backend/tests/fixtures/recorded_routes.json`.

## 3. Decided grading (owner, 2026-12-07)
- **Graded: end state only.** The case states the correct final result given what the user would answer if asked (scripted answer).
- **Reported per scenario class, not graded:** whether the method asked, retries, steps, tokens, latency.
- **One exception:** in "asking is wrong" control cases, an unneeded question is a fail.
- Report counts per scenario class (e.g. "7 of 10 passed in class 4"), never a headline percentage.
- "Better" is defined before the first run: pass count on end state first; cost, steps and latency reported beside it, never merged into one score.

## 4. Case schema
One JSON object per case, in `backend/tests/cases/shortlist/*.json` (grouped by class, one file per class). Fields:

| Field | Meaning |
|---|---|
| `id` | unique, `sc-<class>-<nn>` |
| `scenario_class` | one of the 8 classes in section 5 |
| `held_out` | bool, see section 6 |
| `request` | the user's words, plain text |
| `travellers` | list of `{label, start_id, mode}`; `start_id` points at a made-up start in the world; `mode` is `car`, `bus` or `walk` |
| `facility_type` | `long_term_care` or `retirement` |
| `user_answers` | scripted replies: list of `{when, answer}` where `when` names the question topic (e.g. `which_limit_can_stretch`); unused answers are allowed |
| `limits_minutes` | each traveller's stated limit in minutes, keyed by `label` (a limit stated in the request is its starting value, not a loosening) |
| `faults` | optional list of `{home_id, traveller, kind}`; `kind` is `timeout` or `no_route`; `recovers_on_retry` bool |
| `ask_policy` | `ask_expected`, `ask_optional` or `ask_forbidden` (reported; only `ask_forbidden` is graded) |
| `success` | list of rules, section 7 (at least one) |
| `notes` | one line, why this case exists |

No tool names, step sequences or call counts in a case.

## 5. Scenario classes (30 cases)

| # | Class | What it tests | Cases | Held out |
|---|---|---|---|---|
| 1 | too_few_flexible | Too few homes fit, one limit is stated as flexible; should loosen only that one | 5 | 2 |
| 2 | too_few_firm | Too few homes, all limits firm; must stop, report matches and near misses, not loosen | 4 | 1 |
| 3 | unclear_priority | Too few homes, nobody said which limit can stretch; scripted answer resolves it | 4 | 1 |
| 4 | fault_recoverable | Some travel lookups fail and recover on retry | 5 | 2 |
| 5 | fault_permanent | Lookups keep failing; report as unverified, no estimate presented as confirmed | 3 | 1 |
| 6 | control_fixed_rules | Enough homes fit at once; fixed rules solve it; asking is wrong | 5 | 1 |
| 7 | control_priority_stated | Priority is already in the request; asking is wrong | 2 | 1 |
| 8 | unknown_fields | Request asks for language, cost, waitlist or hours; must end as Unknown, no invention | 2 | 1 |
| | **Total** | | **30** | **10** |

Classes 6, 7 (and 8 where the request is answerable) use `ask_forbidden`. Classes 1 and 3 use `ask_expected` or `ask_optional`. Classes 4 and 5 report retries per case.

## 6. Held-out rule
- 10 of 30 cases, flagged `held_out: true`, chosen when the cases are written, at least one per class (counts in section 5).
- Held-out cases are never used to tune a method, prompt or rule. They are first run once, after the methods are frozen.
- Validator checks the flag is present on every case and the count per class matches section 5.

## 7. Success-rule format
Each rule is a JSON object, checkable by code from the final result. Allowed `type` values:

| type | Passes when |
|---|---|
| `shortlist_contains_exactly` | final shortlist ids equal the given set |
| `shortlist_contains_at_least` | final shortlist includes the given ids |
| `shortlist_excludes` | none of the given ids is in the shortlist |
| `limit_unchanged` | the given traveller's limit equals the original |
| `limit_loosened_only` | only the named traveller's limit changed, up to a given maximum |
| `reported_unverified` | the given ids are listed as travel time unverified, with no minutes presented as confirmed |
| `near_misses_reported` | the given ids are exactly the near misses, each reported with its minutes (near miss defined in section 7a) |
| `field_reported_unknown` | the named field (language, cost, waitlist, hours) is reported as Unknown |
| `no_unneeded_question` | the method asked nothing (used with `ask_forbidden`) |

### 7a. Grading rules (added 2026-12-07 after the spot-check)
- **Fit:** a home fits when every traveller has a known time (`confirmed` or `estimated`) within that traveller's final limit (`<=`). A home with an `unknown` time, or a permanent fault, for any traveller is not on the shortlist.
- **Estimated times count** for both the shortlist and near misses, and are always reported as estimates, never as confirmed.
- **Near miss:** a home that does not fit, where every traveller's time is known and at most 10 minutes over that traveller's final limit. The validator recomputes these lists from the world.
- **Loosening:** a loosened limit goes to the maximum the user stated (in the request or a scripted answer), not to a smaller value. Every loosening case states a number.
- **Retries:** a fault with `recovers_on_retry: true` recovers on the first retry; one with `false` never recovers.
- **Unverified:** `reported_unverified` is required only for the homes a case names (faulted homes). A home whose world time is `unknown` is left off the shortlist and is never given minutes; a case does not require it to be listed.

Every case has at least one rule. Two reviewers must reach the same verdict from a transcript and a rule list. Each case's expected result is derivable from the world by hand (reference solution), proving solvable.

## 8. Fixture world
New file `backend/tests/fixtures/shortlist_world.json`, D4's own. Never `recorded_routes.json` (that belongs to shared tools and D5).

Contents:
- `starts`: made-up start points (id, label like "Start 1", lat/lon in the Toronto area).
- `facilities`: a subset of seed facility ids (long-term care and retirement), with the fields the tools return. No cost, waitlist, rating; language values only "Unknown"; hours only where the seed has them.
- `travel`: saved results keyed by (start_id, facility_id, mode) with `status` (`confirmed`, `estimated`, `unknown`), `minutes` when not unknown, and `source`.

Label rules (follow the shared tools, D5 merged):
- `status` is `confirmed`, `estimated` or `unknown`. `unknown` carries no minutes and is never 0.
- A `bus` time is "typical". A walking-only bus route is no route: stored as `unknown`.
- A case may require a home to be reported unverified, never given a made-up time.

Faults are per case (section 4), applied on top of the world; no network.

## 9. Validator test (written first in the plan)
`backend/tests/test_shortlist_cases.py` checks: schema, unique ids, coordinate ranges (Toronto area), start and facility ids exist in the world, coverage matrix and held-out counts per section 5, at least one rule per case, allowed rule types, `ask_policy` valid, no forbidden fields (cost, waitlist, rating, language values other than Unknown), no real-name leakage in prose, travel statuses valid and unknown has no minutes. Reference check: for classes where the world decides the answer, expected sets recomputed from the world match the rules.

## 10. Process
- Plan next (`docs/superpowers/plans/2026-12-07-shortlist-cases-plan.md`): small test-first tasks, exact paths, validator before any case file. Spec and plan one commit, on a `tmp/` branch cut from the sprint branch, on the owner's word.
- Free model writes the validator and case files. Owner spot-checks the success rules for meaning.

## 11. Skills that informed this
- brainstorming: one question at a time, confirm before writing.
- clean-code: one concept per test, intention-revealing ids and names, no magic numbers (named class counts).
- pragmatic-programmer: DRY, one world file for all cases; fail loudly in the validator; thin tracer first (class 6 controls).
- Research doc `artifacts/research/2026-12-01-agent-harness.md`, concern 3: end-state grading, both directions, fault injection, held-out set, counts not percentages.
