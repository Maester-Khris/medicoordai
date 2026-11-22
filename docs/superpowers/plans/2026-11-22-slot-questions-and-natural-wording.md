# Slot Questions and Natural Wording Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** One focused question per turn, a yes/no/not sure question answerable by one tap, no change to how severity is decided.

**Architecture:** The model may call a second tool `ask_slot(slot_type)` alongside its question text. Code validates the slot against a closed table and attaches `question` (options with canned texts) to the chat response. A tap comes back as the canned text plus `answer`, is validated against the same table, and then travels as ordinary text. Two server-side events measure the tap rate. A `natural` prompt style, behind a flag, enforces one question per turn.

**Tech Stack:** FastAPI, Pydantic, existing LLM client layer (`llm/tools.py`, `services/llm_agent.py`), Postgres via `demo_db` + alembic, pytest.

**Spec:** `docs/superpowers/specs/2026-11-22-slot-questions-and-natural-wording-design.md`

**Lenses applied:** clean-architecture (the slot table is a pure module with no framework imports; the route and agent depend on it, not the reverse), pragmatic-programmer (tracer first: the provider spike decides whether the design works before building on it; one table, no duplicated option text), clean-code (small named checks), release-it (flags off at deploy, a bad model output falls back to typed, no new failure path for chat), ddia-systems and Postgres practices (events are append-only, closed ids only, the unique index is narrowed deliberately, migration is expand-only), TDD.

## Global Constraints
- Python via `source /home/niki/Documents/workenv/pydev/bin/activate`; `doppler run --` unless already exported.
- Type hints on all signatures; Pydantic models for bodies; matching types in `shared/types.ts` first.
- Settings: `FOLLOWUP_STYLE` (`legacy` default | `natural`), `SLOT_BUTTONS_ENABLED` (default off). With both off the system prompt, tool list, responses and events are **byte-identical to today**.
- Active slot types in this sprint: `yes_no_unsure` only; `pain_band`, `onset`, `duration` are reserved and rejected.
- Canned texts: `yes` / "Yes" / "Yes."; `no` / "No" / "No."; `unsure` / "Not sure" / "I'm not sure."
- Buttons only if the model's text has exactly one `?`. `triage_response` always wins over `ask_slot`. Past the cap, no question.
- Events: `slot_asked` (slot_type) and `answer_tapped` (slot_type, option_id), server-side only, closed ids only, never message text.
- Commits: conventional, one logical commit per task, **each needs the user's explicit approval**, no AI attribution. Never on `main` or `preview`. Severity schema untouched; floor and mismatch check stay in shadow.
- Paid or free-tier provider calls (the spike, the T1b eval run) are announced to the user first.

## Review Focus
- Model text with two `?`: plain text, no `question`, no `slot_asked` (Task 3).
- `ask_slot` and `triage_response` in the same turn: classification wins, no question (Task 3).
- `ask_slot` with an unknown or reserved slot, or with no text: typed fallback, nothing recorded (Task 3).
- A tap whose `option_id` is unknown or whose text does not match the table: handled as typed, no `answer_tapped` (Tasks 2, 6).
- Both flags off: prompt text, tools and response shape unchanged (Tasks 3, 4, 6).
- A tap sent while `SLOT_BUTTONS_ENABLED` is off: handled as typed (Task 6).

## File Structure
- Create `backend/services/slots.py` (closed table, validators), `backend/scripts/slot_spike.py` (provider spike, throwaway), `backend/scripts/symptom_eval/cost_summary.py`, `migrations/postgres/versions/<date>_0007_slot_events.py` (use the next free revision number if lookup's 0006 has not landed)
- Modify `shared/types.ts`, `backend/models.py`, `backend/config.py`, `backend/llm/tools.py`, `backend/llm/prompts.py`, `backend/services/llm_agent.py`, `backend/routers/chat.py`, `backend/services/guest_store.py`, `docs/API.md`
- Tests beside existing ones: `tests/test_slots.py`, `tests/llm/test_ask_slot.py`, `tests/llm/test_prompt_styles.py`, `tests/test_chat.py` (extend), `tests/test_guest_store.py` (extend), `tests/scripts/test_cost_summary.py`

Merge note: the lookup plan also edits `shared/types.ts`, `models.py`, `config.py` and `docs/API.md` and adds a migration. Work in separate worktrees and merge one after the other; conflicts are additive.

Suggested executors (budget-router): Tasks 2-7 are agy candidates (Gemini 4 Hydrogen, high) once their tests are committed on a `tmp/agy-*` branch; Tasks 1 and 3's spike, and the final review, stay with Claude.

---

### Task 1: Contract, flags, API doc
**Files:** Modify `shared/types.ts`, `backend/models.py`, `backend/config.py`, `docs/API.md`; Test `tests/test_config.py`, `tests/test_models.py`

**Interfaces — Produces:**
- `shared/types.ts`: `SlotType = 'yes_no_unsure'`, `AnswerOption {id: string; label: string; text: string}`, `AnswerQuestion {slot_type: SlotType; options: AnswerOption[]}`, `TappedAnswer {slot_type: SlotType; option_id: string}`; `ChatMessageResponse.question: AnswerQuestion | null`.
- `models.py`: the same as Pydantic models; `SendMessageRequest.answer: TappedAnswer | None = None`.
- `config.py`: `followup_style() -> Literal["legacy", "natural"]` (anything else falls back to `legacy` with one warning), `slot_buttons_enabled() -> bool`.

- [ ] **Step 1: Failing tests:** both settings default to legacy / false; `FOLLOWUP_STYLE=natural` and `SLOT_BUTTONS_ENABLED=true` are honoured; `FOLLOWUP_STYLE=bogus` gives `legacy`; `SendMessageRequest` accepts a body without `answer` and with `answer={"slot_type":"yes_no_unsure","option_id":"yes"}`; rejects `slot_type="pain_band"`.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_config.py tests/test_models.py -q`; expect the new tests to fail.
- [ ] **Step 3:** Add types in `shared/types.ts` first, then models and config helpers; document the `question` field, the `answer` field, the two flags and the two event types in `docs/API.md`.
- [ ] **Step 4:** Run the same command and `cd webapp && npx tsc -b`; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: add the slot question contract and its two flags`

### Task 2: Slot table and validators
**Files:** Create `backend/services/slots.py`; Test `backend/tests/test_slots.py`

**Interfaces — Produces:** `ACTIVE_SLOT_TYPES: tuple[str, ...] = ("yes_no_unsure",)`; `build_question(slot_type: str) -> AnswerQuestion | None` (None for unknown, reserved or inactive types); `is_valid_tap(answer: TappedAnswer, content: str) -> bool` (option id in the slot's table and `content` equal to that option's `text`); `has_single_question(text: str) -> bool` (exactly one `?`).

- [ ] **Step 1: Failing tests:** `build_question("yes_no_unsure")` returns options with the three ids, labels and texts from Global Constraints, in the order yes, no, unsure; `build_question("pain_band")` and `""` return `None`; `is_valid_tap` true for `("yes","Yes.")`, false for `("yes","Yes")`, `("maybe","Yes.")`, `("yes","No.")`, and for slot `pain_band`; `has_single_question`: `"Does it hurt when you breathe in?"` true, `"Fever? Cough?"` false, `"I see."` false, `""` false.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_slots.py -q`; expect failure.
- [ ] **Step 3:** Implement a pure module (no FastAPI, no config import): one dict is the single source of the option table.
- [ ] **Step 4:** Run the file; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: add the closed slot table and its validators`

### Task 3: `ask_slot` tool and agent branch (with the provider spike first)
**Files:** Create `backend/scripts/slot_spike.py`; Modify `backend/llm/tools.py`, `backend/services/llm_agent.py`; Test `backend/tests/llm/test_ask_slot.py`

**Interfaces — Consumes:** Task 1 flags, Task 2 `build_question`, `has_single_question`. **Produces:** `ASK_SLOT: ToolDefinition` (one parameter `slot_type`, enum from `ACTIVE_SLOT_TYPES`); the tool list sent to the model includes `ASK_SLOT` only when `slot_buttons_enabled()`; the follow-up result dict from `_followup` gains `"question": dict | None`.

- [ ] **Step 1 (spike, Claude, announce first):** write the throwaway script that sends one fixed prompt per configured provider (Groq, Anthropic, OpenAI-compatible) with `ASK_SLOT` available and prints, per provider, whether the reply contained both text and an `ask_slot` call. Run it once per provider and record the outcome in the task summary. A provider that cannot do both is treated as typed-only; if none can, stop and return to the user.
- [ ] **Step 2: Failing tests** (fake client returning scripted `LLMResponse`): text `"Does it hurt when you breathe in?"` plus `ask_slot("yes_no_unsure")` gives a follow-up with `question` equal to `build_question(...)`; two `?` gives `question=None`; unknown slot, reserved slot, and empty text each give a typed follow-up with `question=None` (empty text uses the existing generic fallback line); `ask_slot` plus `triage_response` in one turn returns the triage result; flag off: the tool list passed to the client equals today's `ALL_TOOLS` and an `ask_slot` call is ignored as typed; past the cap, `question=None`; `ask_slot` is never logged as `unexpected_tool_call`.
- [ ] **Step 3:** Run `cd backend && pytest tests/llm/test_ask_slot.py tests/llm -q`; expect the new tests to fail and the rest to pass.
- [ ] **Step 4:** Implement the tool and the branch in `_run`, with `triage_response` precedence unchanged.
- [ ] **Step 5:** Run `cd backend && pytest tests/llm -q`; expect green.
- [ ] **Step 6:** Commit (after approval): `feat: let the model offer a tappable yes/no question through ask_slot`

### Task 4: Natural prompt style
**Files:** Modify `backend/llm/prompts.py`; Test `backend/tests/llm/test_prompt_styles.py`

**Interfaces — Produces:** `build_system_prompt(max_followups: int = 4, style: Literal["legacy","natural"] = "legacy") -> str`; `LLMAgent` passes `followup_style()`.

- [ ] **Step 1: Failing tests:** `build_system_prompt(4)` and `build_system_prompt(4, "legacy")` equal the current text exactly (compare against a stored sha256 of today's output); `natural` contains the rules "one question" per turn, at most two related questions on separate lines, "never a numbered list", skip what the patient already answered, plain everyday language, and (only when slot buttons are enabled) the `ask_slot` guidance; `natural` still contains the Hard Rules, the EMERGENCY exception and the four sufficiency criteria word for word; `natural` no longer says "Ask 2-3 focused" or "ask all questions in a single message".
- [ ] **Step 2:** Run `cd backend && pytest tests/llm/test_prompt_styles.py -q`; expect failure.
- [ ] **Step 3:** Implement as an alternative flow-and-style block that replaces only those sections; the legacy text is not edited.
- [ ] **Step 4:** Run `cd backend && pytest tests/llm -q`; expect green.
- [ ] **Step 5:** Commit (after approval): `feat: add the natural follow-up prompt style behind a flag`

### Task 5: Events migration and store
**Files:** Create `migrations/postgres/versions/<date>_0007_slot_events.py`; Modify `backend/services/guest_store.py`; Test `backend/tests/test_guest_store.py`

**Interfaces — Produces:** `record_slot_event(guest_id: str, event_type: Literal["slot_asked","answer_tapped"], session_id: str, slot_type: str, option_id: str | None = None) -> bool` (False for a non-UUID or unowned session, like `record_event`).

- [ ] **Step 1: Failing tests** (patched `demo_db`): `slot_asked` inserts slot_type with option_id NULL; `answer_tapped` inserts both; an unowned session returns False and inserts nothing; the SQL repeats the narrowed index predicate in its conflict clause.
- [ ] **Step 2:** Run `cd backend && pytest tests/test_guest_store.py -q`; expect failure.
- [ ] **Step 3:** Migration (revises the latest revision): add nullable `slot_type` and `option_id` text columns, widen `events_type_check` with the two new types, and narrow the unique index to `type not in ('mode_changed','slot_asked','answer_tapped')` (same pattern as 0005, expand-only; note in the docstring that the backend ships with it). Implement the store function.
- [ ] **Step 4:** Run the file; apply to the local demo database and check the new columns exist.
- [ ] **Step 5:** Commit (after approval): `feat: record slot_asked and answer_tapped events`

### Task 6: Chat route wiring
**Files:** Modify `backend/routers/chat.py`; Test `backend/tests/test_chat.py`

**Interfaces — Consumes:** Tasks 1-5. **Produces:** `POST /chat/message` accepts `answer`; the response includes `question`.

- [ ] **Step 1: Failing tests:** a valid tap (`yes`, content `"Yes."`) records `answer_tapped` and the agent receives the text unchanged; a tap with mismatched text, unknown option, or while `SLOT_BUTTONS_ENABLED` is off records nothing and is handled as typed; a response with a question records `slot_asked`; a response without one records none; the response always contains the `question` key (null when absent); non-guest actors record no events; an event write failure never fails the request (existing best-effort pattern).
- [ ] **Step 2:** Run `cd backend && pytest tests/test_chat.py -q`; expect failure.
- [ ] **Step 3:** Implement by validating with `is_valid_tap`, passing the result's `question` into the response and recording events through the existing best-effort helper.
- [ ] **Step 4:** Run `cd backend && pytest -q` (whole suite) and `ruff check`; expect green; report any failure by name.
- [ ] **Step 5:** Commit (after approval): `feat: carry slot questions and tapped answers through the chat route`

### Task 7: Cost summary for the gate
**Files:** Create `backend/scripts/symptom_eval/cost_summary.py`; Test `backend/tests/scripts/test_cost_summary.py`

**Interfaces — Produces:** `summarize(rows: list[dict]) -> dict[str, dict[str, float]]` keyed by provider, with `mean_assistant_turns` and `mean_tokens`; a CLI `python cost_summary.py <variant.jsonl> [<other.jsonl>]` printing one table and the spec's three checks (turns ≤ baseline + 1, tokens ≤ 1.5 × baseline) for a pair.

- [ ] **Step 1: Failing tests** with a small fixture: per-provider means from `transcript[*].tokens_used`; the check passes at turns +1.0 and tokens 1.5×, fails just above each.
- [ ] **Step 2:** Run `cd backend && pytest tests/scripts/test_cost_summary.py -q`; expect failure.
- [ ] **Step 3:** Implement; check against `results/full-ollama-2026-11-10/lay.jsonl` (provider off mean about 4,624 tokens).
- [ ] **Step 4:** Run the test; expect pass.
- [ ] **Step 5:** Commit (after approval): `feat: summarize turns and tokens per conversation for the eval gate`

### Task 8: Close-out (outside this plan's code)
- [ ] Run `graphify update .`, the full backend suite and `npx tsc -b`; report failures by name.
- [ ] The T1b run (natural vs legacy on the 27 vignettes, lay set; about $0.20 to $0.50 on Ollama Cloud for lay only) is a separate announced CLI job, resumable from its checkpoint; Haiku simulator use depends on the remaining Claude budget.
- [ ] T2b (button UI) gets its own spec-backed plan after the contract merges.
