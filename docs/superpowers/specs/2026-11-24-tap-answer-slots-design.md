# Tap-to-answer slots: pain, duration, onset (T2b design)

Sprint 25 (Natural Language and Lookup), task T2b. Branch `feat/natural-language-and-lookup`. Status: **draft, awaiting approval**. Builds on the S1 contract in `2026-11-22-slot-questions-and-natural-wording-design.md` (read it first; this spec only states what changes).

## Intent
The follow-up questions the models really ask are not yes/no. In the live spike, 24 of 25 text replies asked how long or when it started (duration, onset) or how bad it is (pain). Those can be answered with one tap from a few plain-language choices. A tap becomes ordinary conversation text, so severity logic, the red-flag floor, the eval path and history are unchanged. Every provider (Groq, OpenAI, Anthropic, Ollama or any other leg) must produce buttons, so a deterministic code-side fallback covers the providers that do not call the tool.

## What the spike proved (not redone here)
- Yes/no buttons are **dropped** (user decision 2026-11-24): the natural prompt gets open questions, 0 closed questions in 20 live prompts on Groq and OpenAI.
- With the types `pain_band`, `duration`, `onset` offered, Groq 10/10 and Anthropic 10/10 called `ask_slot` with the matching type; gpt-4o-mini 0/10 (it ignores an optional tool; 5/5 when forced). Scoring used a keyword rule on the question text, n=10 per provider, approximate.
- Forcing the tool on every turn is not usable: an open question cannot be forced into yes/no, and Groq refuses.

## Goals
- A tap button set for the three question kinds above, on desktop panel and mobile sheet, with the typed path always open.
- Buttons on every provider, through the model's call or the code-side fallback.
- A false button (one that does not fit the question) is treated as worse than a missed button.
- Measurable against the Sprint 25 gate (turns, tokens, emergent under-triage) and live (tap rate, completion).

## Non-goals and anti-goals
- Red-flag yes/no screening buttons (clinical-content decision, separate).
- The generic-fallback-line investigation, the lookup branch, S2, the CHANGELOG (the user edits it).
- Storing the question on the message (reload loses buttons, accepted in S1).
- Anti-goal: a button set that nudges a patient to under-describe. The typed path stays one tap away and nothing in the prompt discourages free text.

## Approaches considered
| | How | Trade-off |
|---|---|---|
| **A (chosen, per user)** | Model may call `ask_slot` with one of three types; code falls back to keyword rules when no usable call comes back | Best recall on Groq/Anthropic, deterministic floor on OpenAI and the rest; two paths to test |
| B | Rules only, drop the tool | One path, no prompt or tool tokens, same worst case. The model path adds recall only if it measurably beats the rules |
| C | Model only (what S1 shipped) | OpenAI gets zero buttons; fails the "every provider" requirement |

A is built because Option A code already exists and the user set the worst-case requirement. The acceptance run (below) records rule recall against model recall; if the rules alone match the model, B is the follow-up simplification, not a rewrite.

## Design

### 1. Option sets (closed table in `services/slots.py`, the only source)
`yes_no_unsure` is **retired from the table** (never shipped; flags are off). The name stays allowed in the database checks so the migration is expand-only. Ids are unique within a slot; canned text is what the tap sends and must read naturally as the patient's own reply.

| slot_type | id | label | canned text |
|---|---|---|---|
| `pain_band` | `mild` | Mild | It's mild. |
| | `moderate` | Moderate | It's moderate. |
| | `severe` | Severe | It's severe. |
| | `worst` | Worst I've had | It's the worst I've ever had. |
| `duration` | `under_hour` | Under an hour | Less than an hour. |
| | `few_hours` | A few hours | A few hours. |
| | `about_day` | About a day | About a day. |
| | `few_days` | A few days | A few days. |
| | `week_plus` | A week or more | A week or more. |
| `onset` | `just_now` | Just now | It just started. |
| | `today` | Earlier today | Earlier today. |
| | `yesterday` | Yesterday | Yesterday. |
| | `few_days_ago` | A few days ago | A few days ago. |
| | `over_week` | Over a week ago | More than a week ago. |

- `pain_band` stores the **band**, never a number, so nothing looks like a validated medical scale. The name is kept from S1 although it also serves "how bad is the rash or dizziness"; the canned texts avoid the word "pain" for that reason.
- Ids `moderate` and `severe` are band names, not severity values. They never enter `Severity` (`routine | moderate | urgent | emergent` stays the only schema); the code and tests keep the two vocabularies apart (the id lives in the slot table only).
- Labels are the whole accessible name: short, plain, no icons or colour as the only signal.
- **For you to confirm (clinical sanity):** the bands and wording above, in particular whether `worst` belongs (see Open decisions: a tapped "worst I've ever had" goes through the same red-flag path as typed text and we do not change the floor here).

### 2. Fallback classifier (`services/slots.py`, pure)
`classify_question(text: str) -> SlotType | None`. It runs only on a follow-up turn, flag on, when the model made no usable `ask_slot` call. It never runs on a `triage_response` turn, a capped turn, or the generic fallback line.

Preconditions (any failure returns `None`): exactly one `?` in the text; the sentence holding the `?` is 200 characters or fewer; that sentence has no ` and ` or ` or ` (an exception for the band list "mild, moderate, or severe"); curly apostrophes normalised, case folded. Rules apply to that sentence only, in this order:

1. `onset`: starts with `when did` and has start/begin/happen/occur/first notice before the end; or `how did it|this start|begin`; or `since when`; or starts with `how long ago`.
2. `duration`: starts with `how long has|have|had` (so "how long can you stand" and "how long did it last" do not match).
3. `pain_band`: contains `mild`, `moderate` or `severe`; or starts with `how bad|severe|intense|strong` followed by is/are/does/do; or `on a scale`; or starts with `how would you rate`; or has `pain level`/`pain intensity`.

Must not match (tests pin each): two-question texts ("How would you describe the pain? Is it mild, moderate, or severe?"), open questions ("What were you doing when it started?", "How would you describe the pain?"), other how/when questions ("How old is your daughter?", "When did you last eat or drink?", "How many times have you vomited?"), compound questions ("How long has she had the fever and been pulling at her ear?"), yes/no questions, and the generic line.

Hand-labelled corpus: the question texts in the two spike files (`step2-detail`, `ext-detail`), de-duplicated, plus written hard negatives, committed as a test fixture (the spike folder is gitignored). **Targets on the fixture:** precision 100% (a single false positive fails the test), recall at least 85% of the matchable questions. The fixture is the rules' own training data, so the live acceptance run supplies the honest number (target precision 95% or better on fresh calls).

### 3. How the model path and the fallback combine
In order, on a non-triage turn with `SLOT_BUTTONS_ENABLED`:
1. A usable `ask_slot` call (slot in the table, question text valid: the message when it holds exactly one question, else the tool's `question`) wins. The question text must pass the same single-clause guard as the rule (`is_single_clause_question`: one `?`, 200 characters or fewer, no ` and ` or ` or ` outside the band list), so the model chooses the slot but the code vets the text. Added after the live run, where a compound question from the model's own call got buttons. When the rule is confident and names a different slot than the model, the rule's slot wins (source `rule`, `slot_disagreement` logged); the model's slot stands when the rule has no opinion. Added after the reruns, where Groq typed "When did the cut happen?" and "How long ago did the ankle injury happen?" as `duration` and the rule, right both times, said `onset`.
2. Otherwise, if the message text passes the classifier, its slot is used (source `rule`).
3. Otherwise a typed question, as today.
When both exist and disagree, the rule's slot wins and `slot_disagreement` is logged (changed from "model wins" after the live reruns; your decision 2026-11-24). The log shows how often the model's slot choice is overridden.

The source (`model` | `rule`) is a structured log field on the `triage_agent_responded` line, not a column: events keep closed ids only and the source is needed for provider diagnosis, not product analytics.

### 4. Contract (shared types first)
- `shared/types.ts`: `SlotType = 'pain_band' | 'duration' | 'onset'`; `AnswerQuestion`, `AnswerOption`, `TappedAnswer` unchanged in shape. Option ids are a closed list shared with the database check (see 5). The send request gains no new field.
- `models.py`: the `SlotType` literal matches; a tap with `yes_no_unsure` or an unknown type is a 422. `is_valid_tap` stays the only gate: option exists in that slot and `content` equals its canned text; otherwise typed.
- `docs/API.md`: the slot section lists the three types and their ids. The `question` field stays always present (null when none).

### 5. Events and migration `0008` (expand-only, revises `0007`)
`slot_asked` and `answer_tapped` keep their columns. `0008` replaces two checks by wider ones: `slot_type in ('yes_no_unsure','pain_band','duration','onset')` and `option_id in (` the three old ids plus the 14 above `)`. Nothing is dropped from a table, the running API is unaffected. Downgrade deletes rows using the new values, then restores the 0007 checks. Never edit `0007` (applied on the rehearsal database). Ship it with the backend (it revises `0007`); rehearse on the local database (port 5433) first.

### 6. Prompt (T1 block, behind both flags)
`_SLOT_BUTTONS_STYLE` is replaced by the extended block proven in the spike (`EXT_STYLE`), minus `yes_no_unsure`: call `ask_slot` with `pain_band` for how bad it is, `duration` for how long it has lasted, `onset` for when or how it started; put the one-sentence question in `question`; never together with `triage_response`; never for any other question. `ASK_SLOT`'s enum comes from `ACTIVE_SLOT_TYPES` (already derived from the table) and its description is rewritten to match. With either flag off the legacy prompt stays byte-identical (the existing hash test pins it) and the tool list is unchanged.

### 7. Webapp
Two chat shells exist and both must work: the desktop `ChatPanel` and the mobile `MobileLayout` + `BottomSheet` (`MessageBubble`). Neither reads `question` or sends `answer` today (`useConversations.sendMessage` drops them). One shared component and one small helper keep the two in step:
- `AnswerButtons({ question, label, disabled, chosenId, onTap })`: native `<button>`s in a `role="group"` named by the question text; the options come from the response, the client holds no table.
- The shell keeps `pendingQuestion` (the last response's `question`, cleared on any send, new conversation, triage result or older-session switch). Buttons render directly under the last assistant bubble only, so a stale set cannot exist.
- A tap calls the shell's existing send path with the option's `text` and `answer: { slot_type, option_id }`, via an extended `sendMessage(sessionId, content, coords, answer?)`.
- Typed path: the textarea (desktop) and omni input (mobile) stay visible and enabled; a quiet line under the buttons reads "Or type your own answer." Typing and sending clears the set.
- Disabled state: while a send is in flight or `isBusy`, the buttons are `disabled` and the tapped one shows as chosen (`aria-pressed`); they stay rendered until the next assistant message replaces them, so focus is never lost to the page body. No auto-focus into the text box after a tap (it would open the phone keyboard).
- Layout: options wrap in a row on wide and medium screens, at least 36 px high with a pointer and 44 px on touch (`pointer: coarse`); phone uses two columns (the odd last option full width) and a single column below about 340 px. Text labels always shown, visible keyboard focus, no colour-only state. The wide layout stays inside the panel; nothing covers the text box.
- Reload: buttons are not restored (S1 decision); the typed path remains.
- No new npm package.

### 8. Measurement and gates
- **Gate (S1 thresholds, you to confirm):** eval on the 27 vignettes, flags on versus the natural flags-off baseline and the legacy baseline, per provider with `cost_summary.py`: mean assistant turns at most baseline + 1, mean tokens at most 1.5 x baseline, emergent under-triage no worse. The nightly gate (7 sentinels) must pass with the flag on before it merges. Flag off at deploy.
- **Reading it:** `cost_summary.py` prints one row per provider; compare rows, never pooled. The eval simulator types its answers, so the gate measures what the prompt and the extra tool cost, not the effect of tapping. The effect is read live.
- **Live (H4, the line in the sand):** tap rate per slot type (`answer_tapped` / `slot_asked`); sessions reaching a recommendation at least equal to before; fewer user turns to recommendation; fallback share per provider from the `source` log field. Short read-only queries are documented in the rollout doc (Task 8).
- **Measurement risk (not fixed here):** 21% of eval replies (675 of 3181) are the generic line "Could you tell me more about your symptoms?" and 17 replies leak raw tool-call text (mostly the full Ollama run of 2026-11-10). Both distort turn counts; read the gate with that in mind and track the investigation as a separate item.

### 9. Rollout and provider matrix
Unit level: corpus test for the classifier; scripted-client tests for the model path and the fallback (no network). Live acceptance (announce the paid calls first; run as detached CLI jobs that print one summary line): the extended spike for the model path and a no-tool pass for the fallback, 10 first-turn prompts per provider per pass, on Groq, OpenAI, Anthropic, plus Ollama Cloud for the fallback only if it is a configured leg (about 60 calls without Ollama, 70 with). Pass criteria: every provider at least 8/10 matchable questions get buttons (model or rule), zero false buttons on a hand check of the shown set, disagreements within 1 in 20. Flags off at deploy; turn `SLOT_BUTTONS_ENABLED` on for guests only after the gate and the nightly pass.

## Open decisions for you
1. Bands and wording in section 1, and whether `worst` stays. Today a tapped "It's the worst I've ever had." passes through the same red-flag check as typed text; I do not change the floor or the mismatch check (both stay in shadow).
2. Fallback precision target 100% on the fixture and 95% live; recall 85%.
3. The rule's slot wins when it is confident and differs from the model's slot (decided 2026-11-24 after the reruns; the earlier "model wins" was reversed for this case only), with the disagreement log.
4. `yes_no_unsure` retired from the table (kept in the database check only).
5. The gate thresholds carried over from S1.

## Skills applied
clean-architecture (classifier and table are pure inner code, the route and the agent only call them; tap validation stays server-side), clean-code (one question per function, named rules), pragmatic-programmer (DRY: one closed table for tool enum, validation and response; tracer first: contract plus table before UI; reversibility: flags and expand-only migration), release-it (flags off at deploy, expand-only migration, per-provider failure isolation, bounded live runs), frontend-design (layout and accessibility rules), test-driven-development (plan style).
