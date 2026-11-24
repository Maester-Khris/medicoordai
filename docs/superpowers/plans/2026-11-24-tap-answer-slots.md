# Tap-to-answer slots (pain, duration, onset) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let a patient answer the model's how-bad, how-long and when-did-it-start questions with one tap, on every provider, without changing severity logic.

**Architecture:** One closed table in `services/slots.py` owns option ids, labels and canned texts and feeds the tool enum, tap validation and the response. A pure classifier in the same module is the deterministic fallback when the model makes no usable `ask_slot` call. The webapp renders one shared button group in both chat shells and sends the tap as ordinary text plus `answer`.

**Tech Stack:** Python 3.11, FastAPI, Pydantic, Alembic; React 18, TypeScript strict, Vitest (jsdom, `react-dom/client`, no testing-library).

**Spec:** `docs/superpowers/specs/2026-11-24-tap-answer-slots-design.md` (read it with this plan; option ids, labels, texts and classifier rules are defined there and copied below only where a test needs them).

## Global Constraints
- Severity values only `routine | moderate | urgent | emergent`; slot option ids `moderate` and `severe` are band ids in the slot table only, never a severity.
- Shared types first (`shared/types.ts`), then Pydantic; type hints on every Python signature; no `any`; no new npm package or Python dependency.
- `SLOT_BUTTONS_ENABLED` and `FOLLOWUP_STYLE` stay off at deploy; floor and mismatch check stay in shadow; legacy prompt byte-identical with the flags off (`tests/llm/test_prompt_styles.py` pins the hash).
- Python only via `source /home/niki/Documents/workenv/pydev/bin/activate`; env via `doppler run --project medicoord --config dev_personal --`; run backend tests from `backend/`.
- Commits: conventional, one line, no body, no AI trailer or mention anywhere; one commit per task, the user approves each message; never on `main` or `preview`.
- Provider calls cost money: announce the count first, run as detached CLI jobs that print one summary line.
- Public text (docs, commit messages) never names a secret variable.
- `backend/scripts/slot_spike.py` stays untracked (Sonar path-handling noise). Task files are under the repo root; `graphify query` before grepping raw source.

## Commit grouping (6 commits in total, user-approved messages)
| # | Content | Tasks |
|---|---|---|
| 1 | Spec and plan (docs, on `tmp/t2b-spec`, then taken into the build branch) | n/a |
| 2 | Option A: `ask_slot` carries the question | 0 |
| 3 | Contract, closed table and migration 0008 | 1, 2 |
| 4 | Classifier and agent integration with the prompt block | 3, 4 |
| 5 | Webapp: transport, button group, desktop and mobile shells | 5, 6, 7 |
| 6 | Rollout and measurement notes | 8 |

Task 9 (live acceptance run) makes no commit. Inside a grouped commit the tasks still run one at a time, each with its own red-green cycle and review; only the commit is shared. Execution: one task is sent to Gemini through `claude-agy-orch` (model Gemini 4 Argon, effort medium), Claude writes the tests first and reviews the diff, then the next task starts. The loop stops and reports at every sensitive step, paid run (Task 9), commit message approval, migration against a real database, or anything that needs a decision.

## Review Focus
Inputs the spec implies that no task would test unprompted, most likely first:
1. A tap whose option id belongs to another slot, or whose text is the canned text of a different option, must be handled as typed (cross-slot replay). Tested in Task 1.
2. A compound or two-question follow-up ("How long has she had the fever and been pulling at her ear?", "...? Is it mild, moderate, or severe?") must get no buttons. Tested in Task 3.
3. A model call to `ask_slot` with the retired `yes_no_unsure`, an unknown slot or broken JSON must fall through to the classifier or a typed question, never raise. Tested in Task 4.
4. A double tap, or a tap while a send is in flight or the busy banner shows, must send once. Tested in Task 5.
5. A tap whose text is "It's the worst I've ever had." must reach the agent as plain user text through the same red-flag path as typed text (no special case, floor unchanged). Tested in Task 4.

---

### Task 0: Land the Option A work (prerequisite)
**Files:** the six already-modified files in the main checkout (`backend/llm/prompts.py`, `backend/llm/tools.py`, `backend/services/llm_agent.py`, `backend/services/slots.py`, `backend/tests/llm/test_ask_slot.py`); leave `backend/scripts/slot_spike.py` untracked.
**Produces:** `ASK_SLOT` with required `question`; `tool_question(raw: object) -> str | None`; `_slot_turn(text, tool_calls) -> tuple[str | None, dict | None]`. Every later task edits these.
- [ ] **Step 1:** Run `pytest -q` from `backend/` in the main checkout; expect the 1597 passing recorded in the handoff.
- [ ] **Step 2:** Ask the user to approve `feat: let ask_slot carry the question text so a call without a message still shows a question`, then commit exactly those five files.
- [ ] **Step 3:** Cut the working branch `tmp/t2b-build` from the sprint branch; the docs worktree `tmp/t2b-spec` is unrelated and gets the one docs commit.

### Task 1: Contract and the closed option table
**Files:**
- Modify: `backend/services/slots.py` (`_SLOTS`, comment), `backend/models.py` (`SlotType`), `shared/types.ts` (`SlotType`), `docs/API.md` (the "slot questions" section)
- Modify tests: `backend/tests/test_slots.py`, `backend/tests/test_models.py`, `backend/tests/test_chat.py`, `backend/tests/test_guest_store.py`, `backend/tests/llm/test_ask_slot.py` (replace `yes_no_unsure` by `duration` where it is only a fixture value)

**Interfaces:**
- Produces: `_SLOTS` with keys `pain_band`, `duration`, `onset` and the 14 rows of spec section 1; `ACTIVE_SLOT_TYPES == ("pain_band", "duration", "onset")`; `build_question(slot_type: str) -> AnswerQuestion | None` and `is_valid_tap(answer: TappedAnswer, content: str) -> bool` unchanged in signature; `SlotType = Literal["pain_band", "duration", "onset"]`.

- [ ] **Step 1: Write failing tests** in `tests/test_slots.py`: `test_each_slot_lists_its_options_in_display_order` (ids per spec section 1, exact order and labels); `test_a_tap_of_every_option_is_valid_with_its_canned_text` (loop all 14); `test_a_tap_with_another_slots_option_id_is_invalid` (`TappedAnswer(slot_type="duration", option_id="mild")`, content `"It's mild."` -> False); `test_the_canned_text_of_another_option_is_invalid` (`duration/few_days` with `"A few hours."` -> False); `test_the_retired_yes_no_slot_is_unknown` (`build_question("yes_no_unsure") is None`); `test_option_ids_are_unique_within_a_slot`. In `tests/test_models.py`: `test_a_tapped_answer_with_the_retired_slot_is_rejected`. In `tests/test_chat.py`: a tap of `onset/yesterday` with `"Yesterday."` records `answer_tapped` with those ids; one with `yes_no_unsure` is 422.
- [ ] **Step 2:** Run `pytest tests/test_slots.py tests/test_models.py tests/test_chat.py -q`; expect FAIL (unknown slots).
- [ ] **Step 3:** Fill `_SLOTS` with the spec table (tuple of `(id, label, text)` per slot, display order); update `SlotType` in `models.py` and `shared/types.ts` (drop the "reserved" comment); rewrite the API.md section (three types, their ids, `yes_no_unsure` now 422).
- [ ] **Step 4:** Fix the remaining tests that used `yes_no_unsure` as a fixture value; run the full `pytest -q` and `npx tsc -b` in `webapp/`; expect all green.
- [ ] **Step 5:** Commit: `feat: add pain, duration and onset to the closed tap-answer table`.

### Task 2: Migration 0008 (expand-only)
**Files:**
- Create: `migrations/postgres/versions/20261124_0008_slot_types.py` (revision `0008`, revises `0007`)
- Modify: `backend/tests/test_guest_store.py` (extend its database-backed cases if the file already runs against the rehearsal database; otherwise add `backend/tests/test_migration_0008.py` that reads the file and asserts the lists)

**Interfaces:** Consumes the 14 option ids and 3 slot types from Task 1. Produces the widened `events_slot_type_check` and `events_option_id_check`; `record_slot_event(guest_id, event_type, session_id, slot_type, option_id)` is unchanged.

- [ ] **Step 1: Write the failing test:** `test_every_table_option_id_is_allowed_by_the_option_check` imports `_SLOTS` and the migration module and asserts the migration's id list is a superset of every table id plus `yes`, `no`, `unsure`, and that its slot list holds the three types plus `yes_no_unsure`. Add `test_downgrade_deletes_rows_that_the_old_checks_would_reject`.
- [ ] **Step 2:** Run it; expect FAIL (no module).
- [ ] **Step 3:** Write the migration: drop and re-add both checks with the wider lists (build the lists from literal tuples in the file, not by importing app code); `downgrade` deletes `slot_asked`/`answer_tapped` rows with a new slot or option id, then restores the 0007 checks. Docstring states: expand-only, deploy with the backend, needs lookup's `0006` in the chain.
- [ ] **Step 4:** Rehearse on the local database (port 5433, scratch alembic copy that includes lookup's `0006`): upgrade to `0008`, insert one row per new slot type through `record_slot_event`, downgrade, upgrade again; expect no error. Run `pytest -q`; expect green.
- [ ] **Step 5:** Commit: `feat: widen the slot event checks for the pain, duration and onset taps`.

### Task 3: Fallback classifier and its corpus
**Files:**
- Modify: `backend/services/slots.py` (add `classify_question`)
- Create: `backend/tests/fixtures/slot_questions.jsonl` (rows `{"text": str, "label": "pain_band" | "duration" | "onset" | null}`), `backend/tests/test_slot_classifier.py`

**Interfaces:**
- Consumes: `has_single_question(text: str) -> bool`.
- Produces: `classify_question(text: str) -> str | None` returning one of `ACTIVE_SLOT_TYPES` or `None`, pure, rules and order exactly as spec section 2.

- [ ] **Step 1: Build the fixture:** from `artifacts/2026-11-23-slot-spike/step2-detail.jsonl` (`text`) and `ext-detail.jsonl` (`shown`), keep non-empty texts, de-duplicate on lower-cased text, hand-label each (`how long ago` -> `onset`; `how long has it been since` -> `duration`), then append at least 15 written negatives including every "must not match" example in the spec (two-question text, "What were you doing when it started?", "How would you describe the pain?", "How old is your daughter?", "When did you last eat or drink?", "How many times have you vomited?", "How long can you stand on it?", the compound fever question, "Are you able to put weight on it?", the generic line). Show the fixture to the user before the commit.
- [ ] **Step 2: Write the failing tests:** `test_no_false_positive_on_the_corpus` (every row labelled null returns None, and every labelled row that returns a type returns its own label; one wrong type fails); `test_recall_on_the_matchable_corpus_is_at_least_85_percent`; named single-case tests `test_two_question_marks_return_none`, `test_a_compound_sentence_returns_none`, `test_an_open_describe_question_returns_none`, `test_when_did_you_last_is_not_onset`, `test_how_long_ago_is_onset`, `test_a_leading_apology_sentence_is_ignored` (the classifier reads the sentence holding the `?`), `test_curly_apostrophes_and_case_do_not_matter`.
- [ ] **Step 3:** Run; expect FAIL (no function).
- [ ] **Step 4:** Implement `classify_question` with module-level compiled patterns named per rule (`_ONSET`, `_DURATION`, `_PAIN_BAND`), precondition helper `_question_sentence(text: str) -> str | None`; keep it under about 40 lines. Loop on the corpus until recall is met without adding a rule that creates a false positive; do not edit a label to pass.
- [ ] **Step 5:** Run `pytest tests/test_slot_classifier.py -q` then full `pytest -q`; expect green.
- [ ] **Step 6:** Commit: `feat: add a rule-based classifier that maps a follow-up question to a tap slot`.

### Task 4: Agent: model call first, fallback second, prompt block
**Files:**
- Modify: `backend/services/llm_agent.py` (`_slot_turn`, the `_run` branch around the `ask_slot` check, the `triage_agent_responded` log inputs via the turn context), `backend/llm/prompts.py` (`_SLOT_BUTTONS_STYLE`), `backend/llm/tools.py` (`ASK_SLOT.description`)
- Test: `backend/tests/llm/test_ask_slot.py`, `backend/tests/llm/test_prompt_styles.py`

**Interfaces:**
- Consumes: `classify_question(text) -> str | None`, `build_question`, `tool_question`, `has_single_question`.
- Produces: `_slot_turn(text: str | None, tool_calls: list[dict]) -> tuple[str | None, dict | None, str | None]` where the third value is the source `"model"`, `"rule"` or `None`; `_run` calls it for every non-triage turn when `slot_buttons_enabled()`, not only when `ask_slot` is present; the response dict keeps `question`; the source is logged as `slot_source`, and `slot_disagreement` is logged when the model's slot differs from `classify_question` on the shown text.

- [ ] **Step 1: Write failing tests** (scripted client, no network): `test_a_text_only_duration_question_gets_buttons_by_rule` (no tool call, text "I'm sorry to hear that. How long has she had the fever?" -> `question.slot_type == "duration"`, source rule); `test_the_models_call_wins_over_the_rule` (text matches duration, call says `pain_band` -> `pain_band`, disagreement logged); `test_a_retired_or_unknown_slot_in_the_call_falls_to_the_rule` (`yes_no_unsure`, then `"nonsense"`, then broken JSON -> no exception, rule or typed); `test_the_fallback_never_runs_when_the_flag_is_off`; `test_the_fallback_never_runs_on_a_triage_turn`; `test_a_two_question_text_gets_no_buttons_from_either_path`; `test_the_generic_fallback_line_gets_no_buttons`; `test_a_tapped_worst_ever_text_reaches_the_agent_as_plain_user_text` (history gets the canned text unchanged, `find_red_flags` is called on it like typed text). In `test_prompt_styles.py`: `test_slot_guidance_names_the_three_types_and_not_yes_no` (block contains `pain_band`, `duration`, `onset`, `ask_slot`; not `yes_no_unsure`; legacy hash test untouched).
- [ ] **Step 2:** Run `pytest tests/llm -q`; expect the new tests FAIL, old ones still pass.
- [ ] **Step 3:** Extend `_slot_turn` as above (call first; on any unusable call, then the rule on the message text; else typed); widen the `_run` condition; replace `_SLOT_BUTTONS_STYLE` with the spike's `EXT_STYLE` minus `yes_no_unsure` (content in spec section 6); rewrite `ASK_SLOT.description` for the three types. Keep the legacy path byte-identical.
- [ ] **Step 4:** Run `pytest -q`; expect green, and the legacy hash test still passes.
- [ ] **Step 5:** Commit: `feat: attach tap buttons from the model call or a code rule and describe the three slots in the prompt`.

### Task 5: Webapp transport and the shared button group
**Files:**
- Modify: `webapp/src/hooks/useConversations.ts` (`sendMessage` signature and body), `webapp/src/hooks/useConversations.test.tsx`
- Create: `webapp/src/components/chat/AnswerButtons.tsx`, `webapp/src/components/chat/AnswerButtons.test.tsx`

**Interfaces:**
- Produces: `sendMessage(sessionId: string, content: string, coords?: { lat: number; lng: number } | null, answer?: TappedAnswer): Promise<SendResult>`, the body gains `answer` only when given; `interface AnswerButtonsProps { question: AnswerQuestion; label: string; disabled: boolean; chosenId: string | null; onTap: (option: AnswerOption) => void }`; `export function AnswerButtons(props: AnswerButtonsProps): JSX.Element`.

- [ ] **Step 1: Write failing tests:** in `useConversations.test.tsx`: `sends answer only when a tap is given` (body JSON has `answer` for a tap, none for typed). In `AnswerButtons.test.tsx` (jsdom, same `createRoot` helper style as `CollapsedChatEntry.test.tsx`): `renders one button per option with its label`; `names the group by the question text` (`role="group"`, `aria-label`); `calls onTap once with the option on click`; `a second click while disabled does not call onTap` (double tap); `marks the chosen option aria-pressed and disables all`; `shows the typed-answer hint`; `focus stays on the tapped button after it is disabled`.
- [ ] **Step 2:** Run `npx vitest run src/hooks/useConversations.test.tsx src/components/chat`; expect FAIL.
- [ ] **Step 3:** Implement per spec section 7: native `<button type="button">`, classes for the row/wrap layout and the 36 px / 44 px (`pointer: coarse`) minimums, two columns on phone with the odd last option full width and one column below 340 px, visible `focus-visible` ring, the hint "Or type your own answer." in a `<p>`. Use the existing Tailwind tokens of `ChatPanel` for colour; no new package.
- [ ] **Step 4:** Run `npx vitest run` and `npx tsc -b`; expect green.
- [ ] **Step 5:** Commit: `feat: add the tap-answer button group and send taps with the message`.

### Task 6: Desktop chat panel
**Files:** Modify `webapp/src/Menucomponents/subcomponent/ChatPanel.tsx` (state, `handleSend`, render under the last assistant bubble); Test `webapp/src/Menucomponents/subcomponent/ChatPanel.test.tsx` (new).
**Interfaces:** Consumes `AnswerButtons`, the extended `sendMessage`. Produces `handleSend(starter?: string, answer?: TappedAnswer)` internally; `pendingQuestion: AnswerQuestion | null` state.
- [ ] **Step 1: Write failing tests** (mock `sendMessage`, mount `ChatPanel` with a user): `shows buttons under the last assistant message when the response has a question`; `a tap sends the canned text and the answer once`; `typing and sending clears the buttons`; `a newer assistant message replaces the set`; `a triage result clears the buttons`; `starting a new conversation or opening a past one clears the buttons`; `the text box stays enabled while buttons show`; `buttons are disabled while busy`.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement: set `pendingQuestion` from `response.question` after a successful send, clear it at the start of every send and in `handleNewConversation`/`handleSelectSession`; render `AnswerButtons` only for `isLastAssistant`; `chosenId` set on tap; `disabled={isBusy || progressStage !== "idle"}`.
- [ ] **Step 4:** Run `npx vitest run` and `npx tsc -b`; expect green. Look at it once in the browser through the user's Chrome (flag on locally via the Makefile local stack), desktop width, and confirm nothing covers the text box.
- [ ] **Step 5:** Commit: `feat: show tap answers in the desktop chat panel`.

### Task 7: Mobile sheet
**Files:** Modify `webapp/src/components/mobile/MobileLayout.tsx` (state, `handleSend`), `webapp/src/components/mobile/BottomSheet.tsx` (`MessageBubble` neighbour render slot via a new optional prop `answerSlot?: ReactNode`); Test `webapp/src/components/mobile/MobileLayout.test.tsx` (new) and a `BottomSheet` case.
**Interfaces:** Consumes `AnswerButtons`. Produces `BottomSheet` prop `answerSlot?: ReactNode` rendered directly under the last assistant bubble inside the message list.
- [ ] **Step 1: Write failing tests:** the same behaviours as Task 6 (`shows`, `tap sends once`, `typing clears`, `triage clears`, `new conversation clears`), plus `the omni input stays visible while buttons show`.
- [ ] **Step 2:** Run; expect FAIL.
- [ ] **Step 3:** Implement as in Task 6; the sheet scroll-to-bottom effect (`messages.length`) must also run when the buttons appear (add the pending question to its dependency list).
- [ ] **Step 4:** Run `npx vitest run` and `npx tsc -b`; expect green. Browser check at 390 px and 320 px: options wrap to two columns then one column, 44 px targets, the sheet scrolls so the buttons are visible, keyboard Tab reaches them before the input.
- [ ] **Step 5:** Commit: `feat: show tap answers in the mobile chat sheet`.

### Task 8: Measurement and rollout notes
**Files:** Create `docs/SLOT_BUTTONS_ROLLOUT.md` (docs only, its own commit).
- [ ] **Step 1:** Write the document: the gate commands (`python backend/scripts/symptom_eval/cost_summary.py <flags-on.jsonl> <baseline.jsonl>`, one run per provider, rows read individually); the nightly 7-sentinel gate as a merge requirement; three read-only queries for the events table (tap rate per `slot_type`, sessions with a `recommendation_shown` event split by whether they had any `answer_tapped`, taps per session); how to read the `slot_source` and `slot_disagreement` log lines per provider; the acceptance criteria of spec section 9; the flag-off-at-deploy and rollback steps (set `SLOT_BUTTONS_ENABLED` off; chat path unchanged). No secret variable names.
- [ ] **Step 2:** Re-read it against spec section 8 for omissions, then commit: `docs: add the tap-answer rollout and measurement notes`.

### Task 9: Live acceptance run (no commit)
Not a code task; the output goes under `artifacts/`, which is gitignored.
- [ ] **Step 1:** Announce the call count to the user first: about 60 provider calls (Groq, OpenAI, Anthropic; 10 first-turn prompts each, two passes), plus 10 Ollama Cloud calls only if it is a configured leg.
- [ ] **Step 2:** Extend the untracked `backend/scripts/slot_spike.py` with `SPIKE_TOOLS=0` (no `ask_slot`, so only the fallback can produce buttons) and have it call `classify_question` and `_slot_turn`; run each pass as a `nohup` CLI job printing one summary line (buttons by source, disagreements, errors).
- [ ] **Step 3:** Apply the spec section 9 pass criteria; hand-check every shown button set for fit; record the numbers (rule recall versus model recall, live precision) in `artifacts/2026-11-23-slot-spike/README.md` and report them to the user. Do not enable the flag.
- [ ] **Step 4:** If rules alone match the model's recall, say so: the spec's Approach B is then a follow-up, not part of this plan.

## Self-review
- Spec coverage: section 1 -> Task 1; 2 -> Task 3; 3 and 6 -> Task 4; 4 -> Task 1; 5 -> Task 2; 7 -> Tasks 5 to 7; 8 -> Tasks 8 and 9; 9 -> Task 9. Open decisions are the user's and gate Tasks 1 and 3.
- Names used across tasks: `classify_question`, `_slot_turn` (three-value return from Task 4 on), `AnswerButtons`, `answerSlot`, `pendingQuestion`, `sendMessage(..., answer?)`.
- Executor per task is decided later; suggested split: Tasks 3 and 5 are code still to be written (candidates for the agy path, tests first by Claude, Opus-medium diff review); Tasks 0, 1, 2, 4 touch committed or uncommitted existing code (Claude).
