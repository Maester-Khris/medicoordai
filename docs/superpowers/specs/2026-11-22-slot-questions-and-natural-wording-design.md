# Slot questions and natural wording (design)

Sprint 25 (Natural Language and Lookup), merged spec S1 + T1 + T2. Branch `feat/natural-language-and-lookup`. Status: **draft, awaiting approval**. The tap-button UI (T2b) is a separate task that builds on the contract defined here.

## Intent
A real user found the follow-up questions robotic. Today every assistant turn asks "2-3 focused clarifying questions in a single message" as a numbered list. This spec changes the conversation shape so that each turn is short and focused, and lets a yes/no question be answered with one tap, without changing how severity is decided.

## What the code does today (read)
- `backend/llm/prompts.py`: the system prompt says to ask 2-3 questions in a single message and gives a four-point sufficiency rule (nature, duration, severity, an associated symptom). `max_followups` (default 4) caps follow-ups; the red-flag reference block injects "(if present, ask: …)" lines from `symptom_triage_data.json`.
- **The question bank is not the cause.** 567 of the 591 questions in `artifacts/followup_question_bank_v3.json` are already in `symptom_triage_data.json` (commit 2318fb0), so the formal-wording hypothesis in the sprint plan is mostly wrong. The robotic shape comes from the prompt's flow and style rules. The bank stays untouched.
- `services/llm_agent.py` `_run`: a turn with no tool call is a text follow-up (`_followup`); a `triage_response` tool call classifies; any other tool name hits `unexpected_tool_call` and returns a generic fallback.
- `routers/chat.py` returns `{user_message, assistant_message, triage}`; messages are plain text and the eval runner works on plain text.
- Events (`events` table, guest-keyed) survive the 30-day session purge by design; messages do not.

## Goals
- One focused question per turn, no numbered lists.
- A yes/no question is answerable by tapping Yes, No or Not sure; a tap becomes ordinary conversation text.
- The cost of a conversation stays bounded (see Measurement).
- Severity logic, the red-flag floor, the escalation checks and the eval path are unchanged.

## Non-goals
- Buttons for pain, onset and duration (v1 keeps them typed and read by the model). The contract below already reserves them, but no UI or prompt rule for them ships in this sprint.
- Rewriting the question bank, the floor and mismatch check (still shadow), the summary block (S2), and the frontend (T2b).

## Design

### Slot types (closed set, owned by code)
`yes_no_unsure` ships active. Reserved, defined but off: `pain_band`, `onset`, `duration` (each needs its own option table and flag when it ships). The model may only choose from the closed set or choose none.

### Contract (shared/types.ts first, then the matching Pydantic models)
```ts
export type SlotType = 'yes_no_unsure'                     // reserved: 'pain_band' | 'onset' | 'duration'
export interface AnswerOption { id: string; label: string; text: string } // text is what the tap sends
export interface AnswerQuestion { slot_type: SlotType; options: AnswerOption[] }
export interface TappedAnswer { slot_type: SlotType; option_id: string }
```
- `ChatMessageResponse` gains `question: AnswerQuestion | null` (null for typed questions, the final triage turn, and capped turns).
- The send-message request gains an optional `answer: TappedAnswer`.
- The option table lives in the backend only and travels in the response, so the client holds no copy. For `yes_no_unsure`: `yes` / Yes / "Yes."; `no` / No / "No."; `unsure` / Not sure / "I'm not sure." Each `text` is deliberately short: the previous assistant question stays in the history just above it.
- The question is **not stored** on the message. After a page reload, an older question shows no buttons and the user types; the typed path is always available.

### How the model picks a slot
A second tool, `ask_slot(slot_type)`, defined once in `llm/tools.py` with the closed set as an enum (the model's text is the question; calling no tool means a typed question). In `_run`:
1. `ask_slot` is a recognized tool, not an "unexpected" one: it never classifies and never ends the conversation.
2. The model's output stays untrusted. A `slot_type` outside the closed set, a disabled type, or a turn that also contains a `triage_response` is ignored and the turn is treated as a typed follow-up. `triage_response` always wins.
3. **Deterministic text check:** buttons are attached only if the model's text contains exactly one question mark (one question). Otherwise the turn renders as plain text.
4. If a provider returns the tool call with no text, the turn is treated as typed with the generic fallback line; there is no canned question text for the model-chosen question.
5. Emergency handling, the minimum-turn gate, `force_classify` at the cap, and the guarded clients are untouched. Past the cap there is no question and no buttons.

A first task spike (tracer bullet) proves that each configured provider (Groq, Anthropic, OpenAI-compatible) can return text and an `ask_slot` call in the same turn. A provider that cannot is simply typed-only.

### Tapped answers
The client sends the option's `text` as the message plus `answer: {slot_type, option_id}`. The server checks `option_id` is in that slot's table and that the message text equals the table's `text` for it; on any mismatch it treats the message as typed and records no tap. From there the message is plain text through the same path as a typed answer, so the eval path, history, summary quotes and groundedness checks are unchanged.

### Prompt (T1)
Behind the setting `FOLLOWUP_STYLE` (`legacy` default, `natural`): the `natural` prompt
- asks **one question per turn** (a button turn is exactly one slot question), with a typed turn allowed at most two related questions, each on its own line, never a numbered list;
- keeps the four sufficiency criteria and `max_followups`, but tells the model to skip anything the patient has already answered, including tapped answers;
- asks in plain everyday language, short sentences, no clinical terms the user did not use;
- tells the model to call `ask_slot` only for questions a yes/no/not sure answer fully covers;
- leaves the Hard Rules, emergency exception and response-style safety rules word for word.
`legacy` is the rollback. The bank and the red-flag reference block are not changed.

### Analytics (approved)
Two new event types in the existing `events` table, **both recorded server-side** (the chat route already knows the session and the validated tap, so the client never posts them):
- `slot_asked`: when a response carries a `question` (columns: `slot_type`).
- `answer_tapped`: when a validated tap arrives (`slot_type`, `option_id`).
Tap rate = taps ÷ asked; typed answers need no event. Migration (next free revision after lookup's 0006) adds nullable `slot_type` and `option_id` columns, widens the type check, and narrows the unique index so these two types can repeat in a session (like `mode_changed`). Closed ids only: no text, no PII.

### Layout contract for T2b (wide, medium, phone)
- Three buttons (Yes, No, Not sure) in one row directly under the question bubble; they never cover the text box, which stays visible.
- **Wide (desktop chat panel) and medium (tablet):** auto-width buttons in a row, at least 36 px high with a pointer, at least 44 px high on touch.
- **Phone:** three equal columns, at least 44 px high; stack to full-width rows below about 340 px.
- Native buttons in a `role="group"` labelled with the question; text labels always shown, never colour alone; visible keyboard focus.
- The buttons disable after a tap or as soon as a newer message arrives; a stale set is never active.

## Measurement and gates
- **Eval (27 vignettes, off and static providers, before any flag):** on the same simulator and model, `natural` vs `legacy`: mean assistant turns no more than baseline + 1; mean tokens per conversation no more than 1.5 × baseline (baseline 5,260 from the Nov 10 run); emergent under-triage count no worse than baseline; the nightly gate (7 sentinels) passes. These thresholds are proposals for you to confirm.
- **Live (W5 line in the sand):** share of sessions reaching a recommendation at least equal to before, and fewer user turns to recommendation; tap rate from the events above.
- Miss response: `FOLLOWUP_STYLE=legacy` and the slot feature flag off; the chat path is unchanged.

## Flags
`FOLLOWUP_STYLE` (`legacy`|`natural`, default `legacy`) and `SLOT_BUTTONS_ENABLED` (default off); both off at deploy. The lay-set regression run (T1b) compares them.

## Open items
- Whether every configured provider returns text plus a tool call in one turn (spike in the first task).
- Thresholds above to confirm.
- Buttons for pain, onset and duration: reserved, no schedule; revisit after the first measurement and user feedback.
- Persisting the question on reload: not in v1.
