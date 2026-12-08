# D6 Two simple shortlist methods: implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two comparison methods for the shortlist cases, (a) fixed rules and (b) one model call plus a fixed script, with offline tests only.

**Architecture:** Both methods depend on a small `ShortlistTools` port and return one `ShortlistResult`. A world-backed port implementation (test support) serves the D4 fixture world and the case's faults. Fit and near-miss rules live in one module, used by both methods and the D4 validator.

**Tech Stack:** Python 3.11, Pydantic models already in `backend/models.py`, pytest (`asyncio.run` style, as in `tests/services/test_map_plan.py`).

**Spec:** `docs/superpowers/specs/2026-12-07-d6-simple-methods-design.md` (and the D4 spec `docs/superpowers/specs/2026-12-07-shortlist-cases-design.md`, section 7a).

## Global Constraints
- Python only from `/home/niki/Documents/workenv/pydev` (`source /home/niki/Documents/workenv/pydev/bin/activate`).
- Run tests from `backend/`: `SUPABASE_URL=x SUPABASE_SERVICE_ROLE_KEY=x UPSTASH_REDIS_URL=x UPSTASH_REDIS_TOKEN=x python -m pytest -q -p no:cacheprovider <paths>`.
- No network, no live model, no paid call. No change to `backend/services/shared_tools.py` or `backend/tests/fixtures/recorded_routes.json`.
- Tests never load `held_out: true` cases.
- `NEAR_MISS_MAX_OVER_MINUTES = 10`; shortlist cut for loosening `MIN_SHORTLIST_SIZE = 3`; travel-time batch size `MAX_HOMES_PER_CALL = 5` (the `TravelTimesInput` limit).
- Retryable reasons: `provider_timeout`, `provider_error`, `rate_limited`. `no_route` is never retried. One retry at most per (home, traveller).
- Fit is `<=` the limit; `estimated` counts; `unknown` never fits and is never given minutes.
- Unknowable fields: `language`, `cost`, `waitlist`, `hours`.
- Type hints on every signature. Commits only on the owner's word; one-line conventional messages; no AI attribution.
- New files may be written by a free model or agy; edits to existing files (`llm/tools.py`, `tests/test_shortlist_cases.py`) are done by Claude.

## Review Focus
- A travel-times answer shorter than the ids asked for: the missing homes count as `unknown` (reason `provider_error`), never a crash. Test in Task 3.
- No homes of the requested type: an empty result and no travel-times call (a call with 0 ids is invalid). Test in Task 3.
- More than 5 homes (every D4 case has 5 to 14): calls are batched at 5. Test in Task 3.
- The model call raises or times out, or returns arguments as malformed JSON: method (b) still returns a result with no stretch and no fields, and the trace names the failure. Tests in Task 5.
- The plan names a traveller that does not exist, or a `max_minutes` not above the limit: rejected, no loosening. Test in Task 5.

---

### Task 1: Domain types, rules and the tool port

**Files:**
- Create: `backend/services/shortlist/__init__.py` (empty)
- Create: `backend/services/shortlist/model.py`
- Create: `backend/services/shortlist/rules.py`
- Modify: `backend/tests/test_shortlist_cases.py` (import the constant instead of defining it)
- Test: `backend/tests/test_shortlist_rules.py`

**Interfaces:**
- Produces, in `model.py` (frozen dataclasses unless noted):
  - `Home(id: str, name: str)`
  - `Traveller(label: str, start_id: str, mode: TravelMode)`
  - `ShortlistRequest(request_text: str, travellers: tuple[Traveller, ...], limits_minutes: Mapping[str, int], facility_type: Literal["long_term_care", "retirement"])`
  - `HomeTimes = dict[str, TravelTimeResult]` (traveller label to result)
  - `NearMiss(home_id: str, times: HomeTimes)`
  - `RunTrace(tool_calls: int = 0, retries: int = 0, model_calls: int = 0, tokens: int = 0, plan_rejected: str | None = None)` (mutable dataclass, filled during a run)
  - `ShortlistResult(shortlist: tuple[str, ...], near_misses: tuple[NearMiss, ...], unverified: tuple[str, ...], final_limits: Mapping[str, int], unknown_fields: tuple[str, ...], questions_asked: tuple[str, ...], trace: RunTrace)`
  - `class ShortlistTools(Protocol)`: `def list_homes(self, facility_type: str) -> list[Home]` and `async def travel_times(self, origin_id: str, home_ids: list[str], mode: TravelMode) -> TravelTimesOutput`
- Produces, in `rules.py`: `NEAR_MISS_MAX_OVER_MINUTES = 10`, `fits(times: HomeTimes, limits: Mapping[str, int]) -> bool`, `is_near_miss(times: HomeTimes, limits: Mapping[str, int]) -> bool`
- `TravelMode`, `TravelTimeResult`, `TravelTimesOutput` come from `backend/models.py`.

- [ ] **Step 1: Write the failing tests** in `backend/tests/test_shortlist_rules.py`, using a helper `t(status, minutes)` that builds a `TravelTimeResult(facility_id="h", minutes=minutes, status=status, source="recorded", reason="ok")`:
  - `test_fits_at_exact_limit`: `fits({"me": t("confirmed", 45)}, {"me": 45})` is True.
  - `test_does_not_fit_one_minute_over`: 46 against 45 is False.
  - `test_estimated_counts_for_fit`: `t("estimated", 30)` against 45 is True.
  - `test_unknown_never_fits`: `t("unknown", None)` is False.
  - `test_every_traveller_must_fit`: me 30 and brother 50 against 45 and 45 is False.
  - `test_near_miss_at_exactly_ten_over`: me 55 against 45 gives `is_near_miss` True.
  - `test_not_near_miss_at_eleven_over`: me 56 against 45 is False.
  - `test_a_fitting_home_is_not_a_near_miss`: 40 against 45 is False.
  - `test_unknown_is_never_a_near_miss`: one traveller unknown, the other 46 against 45, is False.
  - `test_validator_uses_the_shared_cutoff`: `test_shortlist_cases.NEAR_MISS_MAX_OVER_MINUTES is rules.NEAR_MISS_MAX_OVER_MINUTES`.

- [ ] **Step 2: Run and see them fail**

Run: `python -m pytest -q -p no:cacheprovider tests/test_shortlist_rules.py` (with the env from Global Constraints)
Expected: FAIL, `ModuleNotFoundError: services.shortlist`.

- [ ] **Step 3: Implement** `model.py` and `rules.py` with the interfaces above. `is_near_miss` is "does not fit, and fits with every limit raised by the cutoff". In `tests/test_shortlist_cases.py`, replace the local `NEAR_MISS_MAX_OVER_MINUTES = 10` line with `from services.shortlist.rules import NEAR_MISS_MAX_OVER_MINUTES`.

- [ ] **Step 4: Run and see them pass, and the D4 validator still passes**

Run: `python -m pytest -q -p no:cacheprovider tests/test_shortlist_rules.py tests/test_shortlist_cases.py`
Expected: all pass (10 + 22).

- [ ] **Step 5: Commit (owner's word)** `feat: add the shortlist result types, fit rules and tool port`

---

### Task 2: World-backed tools (test support)

**Files:**
- Create: `backend/tests/shortlist_world_tools.py`
- Test: `backend/tests/test_shortlist_world_tools.py`

**Interfaces:**
- Consumes: `Home`, `ShortlistTools` (Task 1).
- Produces: `class WorldShortlistTools` implementing `ShortlistTools`, built as `WorldShortlistTools(world: dict, faults: list[dict], traveller_by_start: Mapping[str, str])`, where `traveller_by_start` maps a start id to the traveller label (faults are keyed by traveller). Attribute `calls: Counter[tuple[str, str]]` counting lookups per (home id, traveller label). Helpers `load_world() -> dict` and `tools_for_case(case: dict) -> WorldShortlistTools`.

- [ ] **Step 1: Write the failing tests** (`asyncio.run`; world from `tests/fixtures/shortlist_world.json`):
  - `test_lists_only_homes_of_the_type`: `list_homes("retirement")` ids are exactly the world's retirement homes.
  - `test_passes_recorded_status_and_minutes_through`: for `start-1`, the `bus` row with status `estimated` comes back `estimated` with the same minutes and `source="recorded"`. Pick the row from the world file in the test, not by hand.
  - `test_unknown_row_has_no_minutes`: a world `unknown` row comes back `unknown`, `minutes is None`.
  - `test_recoverable_fault_fails_once_then_answers`: fault `{"home_id": "home-a", "traveller": "me", "kind": "timeout", "recovers_on_retry": True}`: first call gives `unknown`, reason `provider_timeout`; second call gives the world row; `calls[("home-a", "me")] == 2`.
  - `test_permanent_fault_keeps_failing`: `recovers_on_retry: False`, `kind: "no_route"`: three calls all `unknown`, reason `no_route`.

- [ ] **Step 2: Run and see them fail** (`tests/test_shortlist_world_tools.py`). Expected: `ModuleNotFoundError`.

- [ ] **Step 3: Implement** `WorldShortlistTools`: `travel_times` returns `TravelTimesOutput(mode=mode, results=[...], degraded=False)` in the order of `home_ids`; a failed lookup is `TravelTimeResult(minutes=None, status="unknown", source="unavailable", reason=...)`.

- [ ] **Step 4: Run and see them pass.**

- [ ] **Step 5: Commit (owner's word)** `test: add world-backed shortlist tools for the D4 cases`

---

### Task 3: The fixed script (collect times, retry once, classify)

**Files:**
- Create: `backend/services/shortlist/script.py`
- Test: `backend/tests/test_shortlist_script.py`

**Interfaces:**
- Consumes: Task 1 types and rules; `WorldShortlistTools` (tests only).
- Produces:
  - `MAX_HOMES_PER_CALL = 5`, `RETRYABLE_REASONS = frozenset({"provider_timeout", "provider_error", "rate_limited"})`
  - `async collect_times(tools: ShortlistTools, request: ShortlistRequest, trace: RunTrace) -> dict[str, HomeTimes]`: every home of the type, one `HomeTimes` per home; calls batched at 5 per traveller; then one retry call per traveller for homes whose result is `unknown` with a retryable reason. Counts `trace.tool_calls` per call and `trace.retries` per home retried. A result missing from an answer counts as `unknown`, reason `provider_error`.
  - `classify(times: dict[str, HomeTimes], limits: Mapping[str, int]) -> tuple[tuple[str, ...], tuple[NearMiss, ...], tuple[str, ...]]`: (shortlist, near misses, unverified), each sorted by home id; unverified = homes with any traveller `unknown`.

- [ ] **Step 1: Write the failing tests** (small fake tools in the test file, plus the world tools):
  - `test_batches_travel_time_calls_at_five`: 12 homes and 1 traveller give 3 calls, none with more than 5 ids.
  - `test_no_homes_makes_no_call`: a type with no homes gives `{}` and `trace.tool_calls == 0`.
  - `test_short_answer_counts_missing_homes_as_unknown`: a fake that drops one id; that home is `unknown`, reason `provider_error`, no exception.
  - `test_retries_a_timeout_once`: a recoverable fault gives a fitting home after the retry, with `trace.retries == 1`.
  - `test_no_route_is_not_retried`: a permanent `no_route` fault gives `calls[(home, label)] == 1`.
  - `test_classify_splits_fit_near_miss_unverified`: three hand-built homes, one each, land in the right tuple.

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement** `collect_times` and `classify`.
- [ ] **Step 4: Run and see them pass.**
- [ ] **Step 5: Commit (owner's word)** `feat: add the shortlist fixed script with batching and one retry`

---

### Task 4: Method (a), fixed rules

**Files:**
- Create: `backend/services/shortlist/fixed_rules.py`
- Create: `backend/tests/shortlist_case_checks.py` (test helpers)
- Test: `backend/tests/test_shortlist_fixed_rules.py`

**Interfaces:**
- Consumes: `collect_times`, `classify` (Task 3); `tools_for_case`, `load_world` (Task 2).
- Produces:
  - `async run_fixed_rules(tools: ShortlistTools, request: ShortlistRequest) -> ShortlistResult`: collect, classify with the stated limits; `final_limits` equals the stated limits; `unknown_fields` and `questions_asked` empty; `trace.model_calls == 0`. It does not read `request_text`.
  - In `shortlist_case_checks.py`: `request_from_case(case: dict) -> ShortlistRequest`, `non_held_out_cases(scenario_class: str) -> list[dict]` (reads `tests/cases/shortlist/<class>.json`, keeps `held_out: false` only), and `rule_failures(result: ShortlistResult, case: dict) -> list[str]`, which checks these rule types: `shortlist_contains_exactly`, `shortlist_contains_at_least`, `shortlist_excludes`, `near_misses_reported` (exact set), `reported_unverified` (listed ids are in `unverified`), `limit_unchanged`, `limit_loosened_only` (only that traveller changed, to `max_minutes`), `field_reported_unknown`, `no_unneeded_question`. It returns one message per failed rule. This is a test helper, not the Sprint 27 grader.

- [ ] **Step 1: Write the failing tests:**
  - `test_fixed_rules_passes_its_classes` parametrized over the non-held-out cases of `too_few_firm`, `fault_recoverable`, `fault_permanent`, `control_fixed_rules`: `rule_failures(result, case) == []`.
  - `test_fixed_rules_never_loosens_or_asks`: on every non-held-out `too_few_flexible` case, `final_limits == case["limits_minutes"]` and `questions_asked == ()`.
  - `test_fixed_rules_ignores_the_request_text`: the same case with `request_text` replaced by `""` gives an equal shortlist, near misses and unverified.
  - `test_held_out_cases_are_never_loaded`: every case from `non_held_out_cases` for all 8 classes has `held_out` False.

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement** `run_fixed_rules` and the helpers.
- [ ] **Step 4: Run and see them pass.** If a D4 case fails, stop and report it to the owner: do not change a case file to make a method pass.
- [ ] **Step 5: Commit (owner's word)** `feat: add the fixed-rules shortlist method`

---

### Task 5: Method (b), one model call plus the script

**Files:**
- Modify: `backend/llm/tools.py` (add `EMIT_SHORTLIST_PLAN`; do not add it to `ALL_TOOLS`)
- Create: `backend/services/shortlist/one_call.py`
- Test: `backend/tests/test_shortlist_one_call.py`

**Interfaces:**
- Consumes: Tasks 1 to 4; `BaseLLMClient`, `LLMMessage`, `LLMResponse`, `ToolDefinition` from `backend/llm/base.py`.
- Produces:
  - `EMIT_SHORTLIST_PLAN = ToolDefinition(name="emit_shortlist_plan", ...)` with parameters `stretch` (object `{traveller: string, max_minutes: integer}` or null) and `unknown_fields` (array of enum `language`, `cost`, `waitlist`, `hours`), both required. Description: set `stretch` only when the request states a number of minutes a traveller can go to.
  - `MIN_SHORTLIST_SIZE = 3`, `PLAN_TIMEOUT_SECONDS = 20`
  - `ShortlistPlan(stretch_traveller: str | None, stretch_max_minutes: int | None, unknown_fields: tuple[str, ...])`
  - `parse_shortlist_plan(decoded: object, request: ShortlistRequest) -> ShortlistPlan | str`: returns the plan, or a rejection reason string (`not_an_object`, `unknown_traveller`, `stretch_not_above_limit`, `bad_field`).
  - `async run_one_call(tools: ShortlistTools, llm: BaseLLMClient, request: ShortlistRequest) -> ShortlistResult`: one `llm.chat(..., tools=[EMIT_SHORTLIST_PLAN], temperature=0.0, force_tool="emit_shortlist_plan")` under `asyncio.wait_for(..., PLAN_TIMEOUT_SECONDS)`. Tool-call `arguments` may be a dict or a JSON string, as in `services/map_plan.py`. Any failure (exception, timeout, no matching call, bad JSON, rejected plan) means no stretch and no fields, with `trace.plan_rejected` set to the reason (`model_error`, `no_tool_call`, `bad_json`, or the parse reason). Then: collect, classify with the stated limits; if the shortlist has fewer than `MIN_SHORTLIST_SIZE` homes and the plan has a stretch, reclassify the same times with that one limit raised (no new tool calls). `trace.model_calls == 1`, `trace.tokens` from `usage`. `questions_asked` is always empty.
- System prompt: short, fixed, in `one_call.py`. The user message holds the request text and the traveller labels with their limits. No real names.

- [ ] **Step 1: Write the failing tests** with a `ScriptedLLM(BaseLLMClient)` fake that returns a given `LLMResponse` (or raises) and counts calls:
  - `test_stated_stretch_loosens_only_that_traveller`: non-held-out `too_few_flexible` cases with the scripted plan `{"stretch": {"traveller": <from the case's limit_loosened_only rule>, "max_minutes": <its max_minutes>}, "unknown_fields": []}` give `rule_failures == []`.
  - `test_no_stretch_when_enough_homes_fit`: a `control_fixed_rules` case with a scripted stretch keeps the stated limits.
  - `test_unknown_fields_are_reported`: non-held-out `unknown_fields` cases with the scripted fields give `rule_failures == []`.
  - `test_unknown_traveller_is_rejected`, `test_stretch_not_above_limit_is_rejected`, `test_bad_field_is_rejected`: `parse_shortlist_plan` returns the reason string.
  - `test_arguments_as_json_string_are_read`, `test_malformed_json_falls_back`: the latter gives `plan_rejected == "bad_json"` and the stated limits.
  - `test_model_error_falls_back`: the fake raises; result as fixed rules, `plan_rejected == "model_error"`.
  - `test_exactly_one_model_call`: `ScriptedLLM.calls == 1` on any case.

- [ ] **Step 2: Run and see them fail.**
- [ ] **Step 3: Implement** the tool definition, `parse_shortlist_plan` and `run_one_call`.
- [ ] **Step 4: Run all shortlist tests and see them pass**

Run: `python -m pytest -q -p no:cacheprovider tests/test_shortlist_rules.py tests/test_shortlist_world_tools.py tests/test_shortlist_script.py tests/test_shortlist_fixed_rules.py tests/test_shortlist_one_call.py tests/test_shortlist_cases.py`
Expected: all pass. Then run the full backend suite once; the only accepted failure is the known `host_pin` one in `scripts/symptom_eval/tests/test_run_manifest.py`.

- [ ] **Step 5: Commit (owner's word)** `feat: add the one-call shortlist method`

---

## After the tasks
- CHANGELOG, Sprint 26 item 4: a "D6 built" line (no scored numbers; the grader and run are Sprint 27). Written with the sprint-close changelog commit.
- Skills that informed this plan: clean-architecture (port owned by the methods; world tools as a test adapter), pragmatic-programmer (one home for the fit rules, shared by validator and methods; tracer task order, rules first), clean-code (named constants, one concept per test, test helpers named for what they check).
