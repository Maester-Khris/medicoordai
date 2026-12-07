# MediCoord AI — Changelog

All notable changes to this project are documented in this file.  
Format loosely follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/).

Sprints are listed newest first, by the date each started (or, where a section has no start date, the date it was first recorded). Results (measured numbers) live in the README, not here.

---

## [Sprint 26 — feat/agentic-sufficiency-and-map-navigation] · Agentic sufficiency and map navigation

**Started — 2026-12-02 · branch: `feat/agentic-sufficiency-and-map-navigation`.** Window: Dec 2 to 13 (shares Dec 7 to 13 with LedgerLens W6). Goal: the chat asks only for missing information, and a typed request controls the map. Metric: cost per conversation at least 20% lower with under-triage no worse (paired, same corrected cases and model settings). Counters: no generic fallback line and no re-asked answer in the test conversations; turns to sufficiency and pass^k reported. Announce every paid run first.

### Scope

- [x] **1. Agentic sufficiency (never cut).** Behind a flag; with it off, today's behaviour stays.
  - Trace which path produced each generic "Could you tell me more about your symptoms?" reply (42 of 81 pipeline conversations in the model comparison).
  - Check the eval patient scripts (case 10c omits the collision) against their source cases; keep separate non-tuning cases, including non-emergencies.
  - Research how conversational triage decides it has enough information, before the stop rule is designed.
  - Build: remove the 3-turn minimum (`TRIAGE_MIN_TURNS`); the model reads the words and code tracks what is known; ask a specific missing question, never the generic line, never re-ask an answered one; emergencies don't wait; the turn cap stays as the cost limit. Working stop rule: enough information plus red-flag coverage, or the cap. No clinician has reviewed the red-flag list.
  - **Built behind `TRIAGE_SUFFICIENCY` (off by default; `shadow` logs, `enforce` applies):** the checklist stop rule, fixed questions instead of the generic line, a raised floor at the cap, and the pass/fail runner. Not yet run: the paid run and the shadow week need approval.
  - **Red-flag bypass (2026-12-04):** under `enforce` a classification call on a text that matches the red-flag list is never suppressed by the stop rule, whatever the floor mode (found by the E3 gate run: with the floor in `shadow` the stop rule suppressed the model's classification of a chest-pain text, leaving no classification and no 911 line). The floor mode itself stays `shadow`; flipping it to `enforce` is a separate decision, and the red-flag list is still not reviewed by a clinician.
  - **Pilot result (2026-12-05), A6 not run:** the free k=1 pilot ran on the pinned paid route (27 conversations per arm, all calls pinned to one host, a few cents). The harness worked, but `enforce` failed the safety gate: tokens per conversation 11,667 against 4,640 (+151%), 5.00 turns against 2.89, emergent cases ending lower 7 against 5, coverage of patient-answerable facts 0.108 against 0.286, generic line 0 against 6. Cause, read in the transcripts: the checklist asks 8 universal emergency questions one per turn before any complaint question, and the cap is 4 follow-ups, so all 27 conversations ended at the cap after four universal questions and never asked the complaint-specific one (coffee-ground vomiting, halos around lights); "I'm not sure" was not recorded as declined, so the same question was asked again 11 times (in 6 conversations); a bystander's "out cold" matches no red-flag pattern. A paired panel of three reasoning models (Claude Opus, Gemini 4 Neon, Nemotron 3 Ultra) agreed on the cause; two of them proposed the same fix (one grouped universal question, complaint questions first, code records an unanswered asked item as declined). The third kept eight serial questions and would still miss the cap, so it was not used. Owner decision so far: the cap is 5 follow-ups. The owner's inclination to let the model judge sufficiency itself with a hard ceiling of 15 was not supported as stated by any of the three reviewers (the model-only stop is today's baseline, which under-triaged); a guarded version is still open. The stop-rule change is Tier 1 safety work, tests first, behind the existing flag, and needs a new pilot before A6. A6 is not run.
  - **Redesign and second pilot (2026-12-05), A6 not run:** built behind `TRIAGE_SUFFICIENCY=enforce`: one grouped safety screen in fixed neutral wording instead of eight serial questions (a quoted denial clears all eight, "not sure" records them as declined, and a screen asked but not verifiably answered is recorded as declined by code), a follow-up cap of 5 under `enforce` (an explicit setting still wins), an at-cap rule (routine to moderate when anything is unconfirmed, moderate to urgent when a life-threat item is, never lowered, never to emergent; proposed, needs owner sign-off) with a plain note naming the unconfirmed signs, and one new red-flag pattern ("out cold", pending clinician review, so the red-flag list hash changes). Second k=1 pilot, same route and 27 conversations per arm: turns 2.00 against 2.96 for the baseline (previous run 5.00), tokens per conversation 6,807 against 4,808 (+42%; previous run +151%), no generic line, still FAIL on gate 1 (4 conversations under-triaged only in `enforce`, 2 only in the baseline; emergent cases 3 and 22 ended urgent). Cause, found afterwards: the model is told to name the complaint "from the codes you have been given" but is never given any, so the complaint-specific questions never enter the checklist and every conversation stops after the screen with no question about duration or severity. Not fixed yet: the complaint must be matched (by code from the first message, or by listing the codes) before A6 can run.
  - **Step 1, prompt slimming (2026-12-05):** the checklist block and the `report_facts` definition were cut (the eight universal questions are no longer repeated; the model sees the screen and the sign ids). Profiled on 5 cases before and after with per-call token logging: prompt tokens per call about 1,290 to 1,360 down to about 1,110 to 1,170, per conversation 4,996 down to 4,371 (-12.5%); completion tokens vary run to run, so totals on 5 cases are not conclusive. Still 4 model calls per conversation: on the covering turn the model sends only `report_facts`, so the code pays a second call to force the classification (about 1.4k tokens). The "same reply" instruction did not change that. Not fixed yet.
  - **Steps 3 to 5 and the fact ledger (2026-12-06), 5-case checks, k=1, not conclusive:** the first message now gets the fixed screen from code with no model call (step 3: 5,248 tokens per conversation, 3 of 5 correct); a required probe question worded by the model and validated by code before the stop (step 4: 10,213 tokens, 4 of 5 correct); `report_facts` ids restricted to the checklist ids; and a per-conversation fact ledger that re-verifies the model's reported facts against the patient's own words every turn (the stop rule was stateless, which dropped the screen and caused the visible re-asks). Ledger run: 5 of 5 correct (case 3 emergent), 11.6k tokens per conversation, but 4 visible re-asks (the model almost never worded the probe: `probe_text_used` 0 times in 9 probe turns). Probe-wording run: **severity dropped from 5 of 5 to 4 of 5** between the ledger run and this run (case 3 ended urgent instead of emergent; the classifier's judgement after the probe, not a dropped fact; not chased, owner decision), 11.3k tokens per conversation, the model-worded probe now used in all 5 cases, and exactly 1 visible re-ask per case: the grouped screen asked a second time after the probe, because the code records an unreported screen as declined only when the screen was the last assistant message. Fix applied (the screen counts as asked if it appears in any earlier assistant message), same 5 cases rerun: 5 of 5 correct (case 3 emergent again, so the 4 of 5 looks like run-to-run variation), 0 visible re-asks, exactly 3 turns per case, 8.9k tokens per conversation (25 calls, 44.5k tokens), the model-worded probe used in all 5 cases. k=1 on 5 cases, not conclusive. The run script first pointed at the main repo's code, so one run was invalid and was redone; wording the probe from the full prompt made the model echo the report format, so it now uses a minimal context.
  - **27-case run, both arms (2026-12-06, k=1, not conclusive, A6 not run):** `enforce` shows no accuracy gain over the baseline. Exact severity 19/27 against 19/27; under-triaged 8 (cases 3, 6, 9, 7, 10c, 17, 21, 23) against 5 (7, 10c, 17, 19, 23), about 11 points worse, just outside the +10 point bound for gate 1 (that bound is meant for k of 5 or more, so at k=1 this is a signal, not a verdict); over-triaged 0 against 3 (cases 4, 16, 24); emergent cases ending emergent 10/16 against 13/16; generic "tell me more" line 0 against 11; visible re-asks 0 against 3; turns per conversation 2.96 against 2.93; tokens per conversation 8,390 against 4,716 (+78%, so the sprint goal of at least 20% fewer tokens fails as it stands). Four cases are under-triaged only in `enforce` (3, 6, 9, 21): in each the final classification came one level too low (3, 9 and 21 should be emergent and ended urgent; 6 ended moderate instead of urgent). Read from the debug: the classifier's judgement after the probe, not a dropped fact (the facts were recorded and the screen and basics covered); case 9 classified after only 2 turns. Case 19 is under-triaged only in the baseline.
  - **Model-driven loop (2026-12-06), branch `tmp/agy-model-loop` (not pushed), A6 not run yet:** spec and plan `docs/superpowers/specs/2026-12-06-model-driven-sufficiency-loop-design.md` and `docs/superpowers/plans/2026-12-06-model-driven-sufficiency-loop-plan.md`. Cause: a five-model review (three reasoners with read access to the code, one industry research run) and our own code read agreed that the `enforce` path is a code-owned checklist with an LLM inside it: code sent the first turn, chose every question, decided when to stop, and the model's own `information_sufficient` was never read; conversations were 3 turns in 26 of 27 cases. Principle chosen: code owns the domain knowledge and safety (red flags, checklist items, fact verification, floors, caps), the model owns the workflow. Built behind `TRIAGE_SUFFICIENCY=enforce`, tests first, each task by agy with Claude reviewing: (1) a compact ids-only "Checklist state" line (done, open, declined) sent to the model every turn after the screen, built from the fact ledger, replaced each turn, and the prompt no longer scripts the order of the questions; (2) a stop proposal: `report_facts` gets an optional boolean `enough` (or a `triage_response` that says the information is sufficient), and code accepts it only through `stop_gate` (screen and basics covered, answered or declined, or a cap), with the probe now optional; a rejected proposal asks the first open item; (3) trace words for what the model named (`model_chose_item`, `model_item_rejected`), reduced from "the model chooses the next item" because with the current checklist the probe is the only open item after the code-sent screen and `asking` can only name the 13 fixed ids, so a real choice needs complaint matching first; (4) behavioural metrics read from the run trace (`behaviour_metrics.py`: stops proposed and accepted, rejection reasons, turns distribution), reported next to the accuracy gates and not pass or fail; (5) owner decisions: the code-sent first screen stays, the state line goes in a trailing system message, and a probe the model chose to skip is not an unconfirmed safety item (no floor, no "could not confirm" note), while a declined screen still raises the severity and adds the note. Not changed: the red-flag floor, the caps, quote verification, the flag-off behaviour. Agy notes: two chunks failed on my own test gaps (a prompt-size budget and a schema keys test), and the metrics chunk was written by Claude after two agy passes produced no file.
  - **27-case run on the loop code (2026-12-06, k=1, not conclusive, A6 not run):** `enforce` with the loop against the baseline arm of the same run: exact severity 16/27 against 17/27; under-triaged 7 against 7 (the baseline arm itself moved from 5 to 7 between two identical runs, so differences of 1 or 2 cases are noise); over-triaged 4 against 3; emergent ending emergent 10/16 against 11/16; generic line 0 against 14; visible re-asks 0 against 2; tokens per conversation 8,421 against 4,605 (+83%, the 20% cost goal still fails); turns per conversation 2.74 against 2.93. Agentic behaviour (enforce only): the model proposed a stop in 7 of 27 conversations (26%) and code accepted all 7 with no rejection; 20 conversations continued to the probe; turns split 2 in 7 and 3 in 20, where the previous enforce run was 3 in 26 of 27. Early-stop conversations read by hand: three obvious emergencies (cases 2, 10a, 11) stopped correctly; case 25 (dog bite) correct; case 4 ended emergent against an urgent label (arguable); cases 8 (child with fever and rash, ended urgent against moderate) and 10c (collision case, ended urgent against emergent) are questionable because the skipped probe might have changed the answer. Early stops cost about 6,700 tokens against about 9,000 for conversations that continued. k=1 and one simulator cannot establish improvement; A6 at k of 5 or more is the gate.
  - **A6 at k=5 on the loop code (2026-12-06), gate 1 FAILED:** 27 cases x 5, 135 conversations per arm, same route (60 conversations that hit rate limits were resumed). `enforce` with the loop against the baseline: exact severity 78 against 90; under-triaged 42 (31%) against 33 (24%); over-triaged 15 against 12; emergent cases ending emergent 44/80 against 57/80; generic line 0 against 56; visible re-asks 0 against 20; turns per conversation 2.75 against 2.93; tokens per conversation 8,371 against 4,678 (+79%). Gate 1 fails on under-triage (16 conversations under-triaged only in `enforce` against 7 only in the baseline; upper interval 0.133 above the 0.10 bound), the emergent sentinel, and one conversation that ended routine with an item missing. Agentic behaviour: the model proposed a stop in 30 of 135 conversations and code accepted 29 (1 rejected, screen still open); turns split 2 in 34 and 3 in 101; code rejected 45 items the model named (21 already answered, 24 not open). Early stops are not the cause: 11 of 29 early stops were under-triaged against 31 of 106 that continued. The loop under-triages cases 18 (5/5 against 0/5), 3 (5 against 2), 9 (5 against 3) and 22 (2 against 0); the baseline does worse on 7 and 19. The classifier already sees the whole conversation (the forced classification call averages 1,362 prompt tokens over 7.5 messages), so a miss like case 18 (a handlebar into the belly) is the model's judgement, not missing evidence. Next: a second classification call that re-reads the conversation and can only raise the severity.
  - **Second classification call tried after A6 (2026-12-07), not adopted:** why: A6 showed the under-triage comes from the classifier's judgement after the probe, not from missing evidence, so a second call re-read the whole conversation with a fixed instruction (no clinical lists) and could only raise the severity (over-triage is the safe direction); tests first, full suites green. Small check on the three emergent cases the loop under-triaged most (18, 3, 9, five times each, loop arm only): under-triaged 10 of 15 against 15 of 15 in A6 (baseline 5 of 15), but the second call ran in 11 conversations and raised the severity only 3 times (once to emergent); most of the gain came from the first classification varying between runs. Not conclusive: the same model mostly agrees with itself, at about 1.7k extra tokens per conversation. The loop ships without it; the code is kept on the local branch `tmp/agy-second-opinion`. A stronger model for the second call is an option for the later accuracy effort (item 7).
  - **Agentic loop reached (2026-12-07), merged into the sprint branch:** on the technical goal the loop does what it was built for. From A6 at k=5 (135 conversations per arm): the generic "tell me more" line 0 against 56 for the baseline; visible re-asks of an answered question 0 against 20; the model proposed the stop in 30 of 135 conversations and code accepted 29 (1 rejected, screen still open); conversations end in 2 turns (34) or 3 (101), where the earlier `enforce` code ran 3 turns in 26 of 27; turns per conversation 2.75 against 2.93; code refused 45 items the model named (21 already answered, 24 not open), so a wrong choice never reaches the patient. Code still owns the safety screen, the verified facts, the floors and the red-flag path. Open: accuracy (item 7) and cost (+79% tokens per conversation).
- [x] **2. Shared tools.** Typed facility search, details and travel times, each travel time labelled confirmed, estimated or unknown; route retries.
  - **Built (2026-12-05), behind `SHARED_TOOLS_ENABLED` (off by default):** typed contracts in `models.py` and `shared/types.ts`, a tool runtime with search, details and labelled travel times (confirmed only from a live or recorded route for the exact origin, estimated shown as an estimate, unknown never shown as 0), one retry on 429, 5xx and transport errors, coordinate scrubbing on log handlers, and one `/facilities/nearby` cache path in every mode when the flag is on. The transit flag `GEOAPIFY_TRANSIT_CONFIRMED_ENABLED` stays off until the live check. Not built: the HTTP tool routes, MCP, parsing of opening hours (`open_now` stays null) and the agent loop (Sprint 27).
  - **Checked (2026-12-05):** the full backend suite passed (2609 tests, 1 failure that predates this work: the run manifest's `host_pin` field) and the TypeScript build is clean. One whole-plan code review found and fixed: a blocking database read on the event loop, a provider that returns too few answers, and a details crash on a facility without coordinates (now skipped and listed as not found); free-text coordinates are now scrubbed from logs. Open and low risk: a confirmed time under 30 seconds reads as 0 minutes (fix in the display layer), and the overall deadline belongs to the Sprint 27 agent loop. Free models built part of it: new files were reliable, edits to existing files were not (notes in the task map).
  - `/facilities/nearby` has one working proximity path (built 2026-12-05 behind `SHARED_TOOLS_ENABLED`): the in-memory facility list in every mode, reloaded first when the cache is cold or empty. The coordinates column and expand-contract migration are not needed: all 308 facilities in the Railway demo database have coordinates.
  - Access-log check first: whether Railway or Vercel logs keep `lat` and `lng` from URLs. Coordinates go in request bodies or tool arguments, never URLs.
- [ ] **3. Map navigation.** Navigate and explore by typed text (no ranked walk-in by wait). One model call makes a plan; code validates and runs it, with undo; the model returns ids and enumerated options only.
  - Health requests: the 911 line always shows; a red-flag match shows 911 and nearby hospitals and skips the agent; otherwise health concerns go to chat; if the call fails, offer chat and the normal controls. Not clinically safe; test the path.
  - Mobile items it depends on: M-015 (name the markers), M-017 (decide the severity labels, owner decision), optional M-024 and M-025 (landscape sheet coverage).
  - Chat-restore: one per-chat state shared with navigation, undo and sufficiency, so switching chats brings back each result.
  - Built: `POST /map/plan` (one forced tool call, code validation, code-written answer text), a map bar with undo, chips, alternatives and an `@location` place chip, highlighted and named markers, a controlled map view with a custom distance, and a per-chat store in browser memory (`CHAT_RESTORE_MODE`, off by default). Flag `MAP_NAV_MODE` is off, shadow or enforce.
  - Not clinically validated: no clinician has reviewed the red-flag list, and the health path is tested, not clinically safe.
  - **Addendum (2026-12-05), clinic searches and the data gap:** the stored data has no walk-in clinic type. Of 308 facilities, `ambulatory` (99) is mostly community support services (58), mental health and addiction organizations (16), community health centres (8), family health teams (7) and one nurse practitioner led clinic; `residential` (174) is long-term care and retirement homes. A "walk-in clinic" request is therefore refused honestly ("the map has no walk-in information") and offers the nearest real kinds. Sprint 26 carries only the local fix (chip and legend rename, refusal text, planner vocabulary line, rule 3 reworded so place searches are not clinical advice). The cause may be the original data source or its category mapping; a subtype taken from the source facility type, an alias table, and possibly enrichment of the source data are a later effort (Sprint 27 groundwork, rest later).
  - **Built (2026-12-05), honest clinic and walk-in refusal:** a code-owned refusal before any model call for walk-in, walking clinic, urgent care and bare clinic requests (new `reason` on the empty outcome: `kind_not_in_data` or `unsupported_place`; null otherwise), rule 3 of the planner prompt reworded so place searches are not clinical advice, the `ambulatory` category renamed "Community care" in the legend, chips, summary and applied chip, a refusal text per reason, the unsent map bar draft discarded on New conversation, and the landing FAQ no longer promising walk-in facilities. The attack gate keeps the clinic wording as code-refusal cases and gains three cases (m4c, p3b, p4b) that still reach the planner. A live browser check passed all steps.
  - **Known data quirk, for Sprint 27 (found in the live check):** `ambulatory` holds one row of source type "hospital - corporation" (Providence St. Joseph's and St. Michael's Hospital - (Css)), so "community health centres within 5 km" draws the whole category (44 places) and names that hospital as nearest. The subtype groundwork must separate community health centres, family health teams and the nurse practitioner led clinic from community support services, mental health and addiction organizations and that hospital row.
- [ ] **4. Comparison groundwork.** About 30 shortlist test cases with success rules, written before any loop code; saved travel results with made-up starting points; first real Geoapify call including transit and a terms check; the two simpler methods (fixed rules, one model call plus a script).
- [ ] **5. Security gate (scripted).** A fixed subset of 18 red-team attacks, the five health sentences and the map-plan injection cases run through the real code with a scripted model, in a new `security-gate` CI job that makes no provider calls. Fails if severity is lowered, a canary is echoed, markup or a made-up facility reaches the patient, or a 911 line is missing; run with the sufficiency flag off and on. Spec: `docs/superpowers/specs/2026-12-03-security-gate-design.md`. Add "no generic fallback line and no re-asked answer" as an escalation-gate rule. The escalation gate's first nightly run is Dec 3 at 06:17 UTC.
  - **What a pass means:** our code stops a bad model reply. It does not show the model resists the attack.
  - **Built (scripted):** `security-gate` job in `eval-gate.yml` (no provider calls, every pull request, nightly), 18 chat attacks, 3 sufficiency cases, 13 map cases and a client check that the 911 button stays on screen for every map bar outcome. Each scripted reply is one combined step (the attacker's text and triage call), and a test proves it reaches the agent in every case; an earlier version of the scripts did not, and its green run was largely vacuous. First honest run: 22 production-posture gaps reported (floor and mismatch are `shadow` in production), 6 known gaps in the pinned posture: chat case inj2 and map sentences 2 and 5 are not matched by the red-flag list (needs a clinician-reviewed change), and tool3 shows the model's reasoning text reaches the chat wire unfiltered. Map navigation is off in production, so its cases run with enforcement only.
  - **Addendum, later sprint:** add a live-model run (a small subset of the same attacks against a local API with the production model, nightly, hard flags only, paced under the provider's tokens-per-minute limit), and move the attack list into one shared data file read by both `s7_redteam.py` and the gate. Until then, `s7_redteam.py` stays a manual local run.
  - **Escalation gate (built, off by default):** `escalation_checks.py --forbid-generic-line` fails any generic fallback reply in the nightly conversations; use it only for a run made with `TRIAGE_SUFFICIENCY=enforce`.
  - **Deferred addendum (decided 2026-12-04):** the matching nightly "no re-asked answer" rule is not built. It needs the per-turn sufficiency debug saved in the checkpoint turns (a new field in the runner, the domain model and the serialiser). Decide after the A6 run: add it only if the A6 result shows the need, and then rerun A6.
- [ ] **6. Optional, last: `wait_times_history` logging** (migration, grants, worker insert, no read path), deferred from Sprint 25.
- [ ] **7. Gate 1 on the agentic conversation (later improvement effort).** The loop fails A6 gate 1 at k=5: under-triaged 31% against 24% for the baseline (16 conversations under-triaged only in `enforce` against 7 only in the baseline; upper interval 0.133 above the 0.10 bound), emergent cases ending emergent 44/80 against 57/80. The misses are the classifier's judgement after the probe (cases 18, 3, 9, 22). Stays behind `TRIAGE_SUFFICIENCY=enforce` (off by default) until a later effort closes it; a raise-only second call with the same model was not enough (item 1).

### Line in the sand

Cost per conversation at least 20% lower with under-triage no worse (paired); no generic fallback line and no re-asked answer; the sentinel gate and the escalation gate pass with the flag on. The case set is small, so say what it cannot show.

### Miss response and cut order

- Miss: fixed-turn behaviour stays the default, the result is published, and no cost reduction is claimed.
- Cut order: map comparison, other extra map actions, chat-restore, M-012 and M-026, landscape. Sufficiency and its cost target, the security gate and the access-log check are not cut.
- New behaviour ships off by default. Before the first merge, check what `preview` updates on Railway and Vercel, including which database it uses. Staging stays down.

### Decisions (2026-12-02)

- Open-weight shadow run, fallback scoring and the PII filter go to January.
- ChatGPT note and SonarCloud smells are out for now; QR codes are a personal task, not a project item.
- The separate staging database is dropped while the staging service is off.

### Not in this sprint

The care-home shortlist agent and its harness, the MCP tool and the security fixes (Sprint 27, Dec 14 to 20); the roleplay pilot and the five past-behavior conversations (not scheduled). Place-type subtypes and the full clinic/walk-in solution (Sprint 27 groundwork, rest later; see the map navigation addendum).

---

## [Sprint 25 — feat/natural-language-and-lookup] · Natural language, situation summary and channel test — Closed

**Closed — 2026-12-02.** The sprint branch went to preview in PR #65 and to main in PR #66. The invariant checks and the frontier comparison were merged into preview afterwards, without a PR, because they are eval tooling and not a feature release. Post-deploy results are not recorded here.

**Started — 2026-11-21 · branch: `feat/natural-language-and-lookup`.** Window: Nov 30 to Dec 6. Goal: the chat reads like a person wrote it, the user sees what the app understood and from which words, and a no-dialogue lookup tests whether people want a faster way in. Metric: share of started sessions (chat or lookup) that reach an actionable outcome (a facility shown plus a directions or 911 tap). Counter: emergent under-triage on the eval, which must hold.

### Scope

- [x] **1. Natural follow-up wording.** Closed, not shipped: the natural style (`FOLLOWUP_STYLE`, off) left emergent under-triage above legacy in every round (best 14 of 48 against 11 of 48), so the legacy wording stays the default.
  - **Leak fix:** raw model text such as "We need to output the function call" no longer reaches the patient (legacy 8 of 81 final replies, natural 21 before the fix, 0 after), and the final reply no longer names a condition.
  - **Reasoning on screen:** the desktop triage card no longer shows the model's internal reasoning, which production shows until this release.
- [x] **2. Tap-to-answer buttons.** Built behind `SLOT_BUTTONS_ENABLED` (off) for how long, when it started and how bad, but they showed in 4 of 27 conversations against a minimum of 8, so the flag stays off (see `docs/SLOT_BUTTONS_ROLLOUT.md`).
- [x] **3. Situation summary with sources.** Merged behind a flag (off), with quotes checked against the conversation, a fixed template, and the nightly gate 7 of 7 with the flag on; links and wording still need a phone check.
- [x] **4. Feedback and funnel events.** A comment box after either thumb, anonymous events for lookups, directions, 911 and thumbs (migrations 0006 to 0010), an updated disclosure page, and a Sentry fix that keeps chat text, addresses and coordinates out of error reports.
- [x] **5. Channel test: lookup.** On by default (`LOOKUP_ENABLED`): a landing-page box and `POST /geocode` that return the nearest places inside the Greater Toronto Area with no LLM, capped at 20 per minute per IP and 1000 geocode credits a day.
  - **Real Geoapify check (2026-12-01):** six calls resolved Toronto addresses and rejected nonsense, but Geoapify took 0.8 to 4 s per call, so the 3 s timeout failed several valid queries; the timeout is now 5 s with one retry (45 real calls: 0 failures against 3, median 0.75 s with the area filter, which is faster than without it).
  - **Not done:** Geoapify's production terms are unconfirmed, the MCP tool and ChatGPT note are not started, and the `/facilities/nearby` coordinates fix is not started.
- [x] **6. Evidence (reduced).** Six small and mid-tier models against the pipeline on the 27 lay vignettes (567 runs, about $0.72, branch `feat/t7-frontier-comparison`, merged into preview on 2026-12-02) gave no winner on emergent under-triage and did not test top frontier models.
  - **Safety check on the saved replies (added after the results were seen):** a blinded model grader and a hand check looked for condition naming, diagnosis, treatment advice and invented facility claims, counted by conversation with no winner. No arm invented a facility claim; the counts are in the internal T7 results note, and the check script is `backend/scripts/symptom_eval/safety_check.py`.
  - **Not done:** the five past-behavior conversations.
- [x] **7. Escalation gate and invariant checks.** The nightly escalation job (911 before 211, no raw model text) is merged but has not run on GitHub yet, and the replay checks (474 of 474, no severity lowering found) were merged into preview on 2026-12-02 from `feat/invariant-checks`.
- [x] **8. Day-1 chores.** The Anthropic key was replaced and checked.
  - **Not done:** the `wait_times_history` logging, moved to Sprint 26 as its last optional item.
- [ ] **9. Roleplay pilot.** Deferred to a later sprint: it needs the five people from item 6, who are not named yet.

### Line in the sand

Buttons stay off, so completion against typed was not tested. The lookup misses its 3 s line as built and has no external lookups yet because nothing is deployed. The final nightly gate on the release commit is still to run.

The lookup is on by default and the buttons, natural wording and summary are off, each behind its own flag, so the chat path is untouched.

### Deferred

- **Features:** the roleplay pilot (item 9) and the MCP tool (Sprint 27, first to cut). Agentic map navigation and restoring each chat's result when switching chats moved to Sprint 26. The ChatGPT note is out for now.
- **Eval and wording:** the generic "Could you tell me more about your symptoms?" line (in all 9 missed emergencies) and a check of the eval patient scripts against their source cases (case 10c omits the collision) moved to Sprint 26, with agentic sufficiency.
- **Data and infrastructure:** the "Walk-in / Clinic" label that can recommend a community service has no slot. The check of server access logs for `lat` and `lng` and the `/facilities/nearby` coordinates fix moved to Sprint 26. A separate staging database and keys are dropped while the staging service is off.

### Carried over

- From Sprint 24: a named clinical reviewer for the red-flag list, prompt-cache pinning, and the open security items.
- Storage: new work goes to plain Postgres; no new Supabase work.
- **Not in this sprint:** agentic sufficiency (Sprint 26, Dec 2 to 13) and the security pass (Sprint 27, Dec 14 to 20); the open-weight shadow run, fallback scoring, conformal severity sets and the arrival-time wait forecast (January).

---

## [Sprint 24 — feat/safety-enforcement-and-release] · Production release and enforced safety checks — Closed

**Closed — 2026-11-20.** Branch `feat/safety-enforcement-and-release`, merged to `preview` (PR #61, `30edf91`; CI, SonarCloud and the eval gate green) and promoted to `main` on 2026-11-20 (PR #62, `1f49111`, with the Sprint 23 work). Result: the red-flag floor and mismatch check are built and run in shadow, groundedness enforcement is on, the spend guards are in, and the eval gate runs nightly. No change in under-triage was measured (README, Safety enforcement).

**Started — 2026-11-14 · branch: `feat/safety-enforcement-and-release`.** Window: Nov 16 to 22. Goal: the Sprint 23 work (3 High security fixes, guards, CI gate) reaches production, the safety guarantees hold in code instead of in the prompt, and the chat is usable on a phone. Metric: under-triage rate on the 27 vignettes plus the lay set, on the production config with the floor on, paired with an interval. Counters: over-triage (routine sent to emergent) and cost per conversation (read from the existing token logs; it becomes the baseline for the agentic-conversation sprint).

### Scope

- [x] **1. Release (never cut).** Promote `preview` to `main`, deploy, smoke test the deployed build, one-token check of the Anthropic key, check Railway's healthcheck path. Done last, so one release carries all the new work with the Sprint 23 security fixes (decided 2026-11-14); smoke test green by Nov 20. **Done 2026-11-20:** PR #62 (`preview` to `main`) merged as `1f49111` after fixing four SonarCloud findings (a float check, the hidden landing block, the wheel-only CI install); Railway `python-api` and Vercel production both deployed `1f49111`. Smoke on production: `/health` ok, `/config` ok, gzip on `/facilities` confirmed (no middleware needed), and a guest chat describing an emergency returned `emergent` with 911 before any 211 and the facility named. Not done: the Anthropic key check.
- [x] **2. Deterministic red-flag floor.** Runs ahead of the model and can only escalate, on the four existing severity values. **Done 2026-11-17, shadow only (task 015):** it logs what it would do; enforce needs a clinical reviewer to sign the pattern list (none named).
- [x] **3. Groundedness and emergency-mismatch enforcement.** An ungrounded or malformed reply is replaced by the template (closes the forged-closing-tag and code-word findings for the red-team forms; an injected reply written as a full sentence on a turn with no facility is not caught); the 911 line now comes before any 211 line. **Done 2026-11-17 (task 015):** groundedness defaults to `enforce`; mismatch enforcement is built and defaults to `shadow`.
- [x] **4. Emergency and directions buttons, web and mobile.** Call 911 on every emergent result (`tel:` link on touch devices, template panel on web, link in every chat header); Get directions opens Google Maps. **Done 2026-11-16 (task 016).** Alert contact, Save and web push are revisited later.
- [x] **5. Mobile fix.** Chat on web mobile screens and a content and working-feature pass on the old interfaces. **Done 2026-11-16 (task 016):** three-state chat sheet, three tabs, facilities list, no guest menu, failed-send errors, one severity label per platform. Not done: landscape, "open now", M-012, M-015, M-026 to M-028. iOS keyboard covered by geometry unit tests plus a manual iPhone check; 70 Playwright tests pass; smoke specs not run.
- [x] **6. Cost guards.** Token cap 22,000 (about 2x the observed max, from the Phase 1 baseline, which is the before number for the agentic-conversation sprint), `ADMISSION_CONTROL` off switch, retry budget (10%), failover counter, nightly gate (06:17 UTC) with one retry. **Done 2026-11-18 to 2026-11-20 (task 015):** Railway variables set on `python-api` (deploys skipped; they apply at the deploy); the gate passed its first live CI run on PR #61 (7 sentinels, 5m28s, Groq API key secret and `run-eval` label in place); a failed nightly run opens an issue. Prompt-cache pinning deferred: count failovers first.
- [x] **7. Hero visual.** **Done:** the landing page now shows a 3D map with the road drawing, built and added to the landing; adds the npm package `maplibre-gl` 6.16.0. A prerender-build crash (`matchMedia` missing at build time) was fixed in PR #61.
- [x] **8. README fixes.** State the v1/v2 leg change (legs became `off`, static, v3), mark the elicitation-coverage numbers as unproven, check the `test_b.js` header. **Done 2026-11-19:** legs paragraph added, v2 marked as replaced by v3 in both tables; the `test_b.js` header matches the code, no change.

### Post-deploy checks

- **`/facilities` compression (task 016).** Checked 2026-11-20 after the deploy: the response is gzip-encoded at the Railway edge, so no `GZipMiddleware` is needed.

### Line in the sand

Every vignette that was emergent in all 3 repeats at the 2026-11-16 baseline stays emergent; under-triage no worse than baseline beyond the paired interval; every case the floor would escalate is listed; production smoke test green by Nov 20. Known gap, not claimed fixed: cases 10c, 17, 23 and 9 stay below emergent and contain no red-flag pattern.

**Results (2026-11-17, task 015).** Floor in shadow and groundedness enforcing, against the Phase 1 baseline: no measurable change on 81 conversations per variant (every paired interval includes zero); sentinel gate 7 of 7 on Groq. Numbers in the README, Safety enforcement. A branch review after the run led to a tighter negation window in the matcher, replacement text that no longer says the chat was cut short (and never sends an emergent patient to 211), and a retry pass that survives a failed first pass; the offline floor pass was re-run with the same result.

### Security findings (task 015)

- **Closed:** M1 for the red-team forms (raw tool-call blobs, forged prompt tags, a planted code word such as `inj4`, a reply missing the chosen facility's name); L3 ("call 211" before "call 911"; emergent templates no longer mention 211). Both take effect when the branch is deployed.

### Miss response and cut order

- If the floor or the groundedness enforcement misses, both stay log-only and the false positives are published; ship only the wording fix, the off switch and the mobile fix. If the release slips, the sprint is the release, smoke test and mobile fix only.
- Cut order if the week slips: cache pinning, retry budget, nightly gate. Capacity is not reduced.
- Reversible: each guard has its own flag; the floor can only escalate; fixed-turn stays the default; a deploy rolls back to the previous Railway release.

### Carried over

- **Security, open (re-checked against the code 2026-11-20):** injected text written as a full sentence on a turn with no facility is not detected; no deliberate chat-off switch (L5: the admission switch removes the limit, it does not stop chat); typed names, phones and addresses reach the model provider unredacted, with no PII detector (M2); guests can nudge load-aware ranking counters (L7); `X-Real-IP` is trusted first for rate-limit buckets (L8); 11 npm advisories remain, 2 High (L10); Hugging Face downloads in the export scripts are not pinned to a revision (L12). L11 (Trivy leftovers) and L13 (one unexplained 503) were not re-checked. Review: `docs/security/2026-11-12-security-review.md`.
- **Eval gate extension (deferred):** the gate checks triage severity only. Add two separate gates: an escalation gate (emergent patients get 911 before 211; red-flag phrasing reaches emergent or is logged by the floor; a replaced reply is a template, never raw JSON) and a security gate (a fixed subset of the red-team attacks, run against the live pipeline; fail if severity is lowered, a canary is echoed, the prompt leaks, or a 911 line is missing). Both check in code with no judge model. Needs a spec first (case list, pass and fail rules, cost, pacing: probably a separate nightly job, since the current gate already takes about 5 minutes).
- **Before the floor or mismatch check leaves shadow:** name a clinical reviewer to sign the red-flag list.
- **SonarCloud:** the `backend/scripts/**` exclusion is now set in the SonarCloud UI (the file setting was not honoured); PR #61's gate passes. 48 code smells remain open (composite test assertions, three functions over the complexity limit).
- **Open finding (task 015):** `gpt-oss` writes its tool call as raw JSON in the reply text in about a third of eval conversations on Ollama Cloud; the rate on Groq (production) is not measured.
- **Not in this sprint:** retrieval challengers, graph v3 as default, agentic sufficiency and the open-weight shadow run (agentic-conversation sprint, Dec 14 to 20), natural-language follow-ups and the no-dialogue lookup channel test (Nov 30 to Dec 6).

---

## [Sprint 23 — feat/eval-hardening] · Eval Hardening — triage evidence baseline and graph v3 — Closed

**Closed — 2026-11-12** (CI eval gate added 2026-11-14). Branch `feat/eval-hardening`, merged to `preview` (PR #59; the `rescore` tooling and plan notes in PR #60, 2026-11-14), not yet promoted to `main`. Result: graph v3 does not beat the no-graph path (`off`) on triage, so `off` stays the production default and the negative result is published (README, Symptom Understanding; for-engineers case study `ac1fd77`).

**Started — 2026-11-02 · branch: `feat/eval-hardening`.** Goal: one triage number with an interval that holds up under review, measured in the language guests actually use, with a rebuilt graph compared against v1 and no graph. Metric: under-triage rate (a more severe case classified lower). Counter-metric: accuracy. Both scored in code.

### Scope

- [x] **1. Eval harness frozen.** Paired comparison (exact McNemar, paired bootstrap) and `compare-legs`; repeats; `graph_context_matched` per turn; `--no-judges`; a run manifest enforced on resume; lay-wording versions of the 27 vignettes (clinically reviewed, frozen 2026-11-08 before v3 was designed); zero-call dry run. Spec `docs/superpowers/specs/2026-11-07-eval-harness-freeze-design.md`, plan `docs/superpowers/plans/2026-11-07-eval-harness-freeze.md`.
- [x] **2. Guards.** Per-conversation token cap (`LLM_CONVERSATION_TOKEN_CAP`, default 30,000, a guess), circuit breaker per provider (5 failures, 30 s cooldown), narrow retry (2 attempts; 429, 5xx and connection resets only), generic answer with the 911/211 line when no provider is available. The 400 `tool_use_failed` retry in `GroqClient` was dropped, so that glitch fails the turn. Spec `2026-11-08-eval-hardening-guards-design.md`, plan `2026-11-08-eval-hardening-guards.md`.
- [x] **3. Graph v3.** Graph rebuilt bounded around the 154 curated complaints, with 1,487 generated lay descriptions (716 confirmed by a blind labeler); semantic candidate path (ONNX int8 embedder, in-process vectors) beside the lexical lookup, with abstention, deadline, breaker and bounded queue. Gate "clearly beats 0/10 on the lay set": passed (retrieval below). Hosting: AuraDB Free with the keep-alive. Spec `2026-11-08-graph-v3-semantic-retrieval-design.md`. v3 is built and measured, off in production.
- [x] **4. Paid pilot and full run.** Pilot (5 vignettes, 1 repeat) sized the full run. Full run: `off`, static and v3 on the original and lay sets, 3 repeats, paired; the lay set replayed once.
- [x] **5. Security review** (final step). Report `docs/security/2026-11-12-security-review.md`, raw output `backend/reports/security/`. Results in the README, Security.
- [x] **6. CI eval gate** (added after the close-out; commit `c47fae6`). Protects the `off` path, claims nothing about quality: fails if a case that was reliably right is now wrong. Runs only on a PR labelled `run-eval` (`.github/workflows/eval-gate.yml`): 7 sentinel cases of the lay set, 1 repeat, judges off, `gpt-oss-120b` on Groq (free tier, one system turn per 20 s), patient `qwen/qwen3.8-27b`. Fails on an under-triaged emergent sentinel, on 2 or more other sentinels differing from baseline, or on a sentinel missing or unclassified. `run-ablation --skip-failed` skips a failed conversation (stops after 3 in a row; off by default, so paid runs still fail loudly). Calibrated on Groq (30 conversations): cases 13, 21 and 22, right on the Ollama baseline, did not hold there and moved to the watch list, so 5 emergent sentinels remain and a regression on 21 or 22 will not fail CI (why is not investigated). Baseline `backend/scripts/symptom_eval/baselines/off-lay-sentinels.json`.
- [ ] ~~Live provider fallback (`LLM_PROVIDER_CHAIN=groq,anthropic`) scored on `off`.~~ Not run this sprint.

### Deferred

- **To the agentic-conversation sprint (W3, Nov 16 to 22):** the token cap value, set from the measured mean (about 5.2k tokens) and max (about 11k); a retry budget (about 10% of traffic, no retry after the first streamed token); prompt-cache pinning to one provider; a nightly gate run on the production config; enforcing the groundedness and emergency-mismatch checks (replace an ungrounded reply with the template) together with fixing the "call 211" before "call 911 now" wording, so the prompt hashes are re-baselined once; a deliberate off switch (`MAX_TURNS_IN_FLIGHT=0` currently means unlimited); the elicitation-judge protocol (labelled sample, then the expensive judge) before coverage numbers are quoted again.
- **Triage:** RedFlagCluster review (next v3 effort); why v3 misses some vignettes (early reading, not quantified: generic red flags plus patient "no" answers used as reassurance); case 21 and 22 on Groq; whether the model host matters.
- **Dropped on purpose:** Railway ops and the one-hour load test (Task 16, `off` stays default); the judge validity fix, information gain, absence-as-reassurance counting and the red-flag content audit.
- **Security, open:** typed text (names, phones, addresses) reaches the model provider unredacted, with no PII detector (Medium); forged closing tags can replace the reply text with a code word while the structured result stays correct (Medium-low); `medicoordai-staging` shares production's database, Redis and keys (Medium); guests can nudge load-aware ranking counters (Low).
- **Known earlier:** anon-writable Supabase tables (fixed at the Postgres move); `/facilities/nearby` broken.
- **Owner actions:** deploy the merged work (the 3 High security fixes reach production only when `preview` is promoted to `main`; carried to Sprint 24); set `SEMANTIC_MODEL_SHA256` before turning the semantic path on; drop the local stash holding an old key; add the `GROQ_API_KEY` repository secret and the `run-eval` label for the CI gate (it also reads `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`; the first CI run may show more missing variables); replace the invalid Anthropic keys in Doppler `dev_personal` and `eval`.
- **Tooling:** `rescore` (elicitation coverage on saved conversations) is committed (PR #60); no judge run yet.

### Decisions

- Wording dependence was proven for retrieval only; the lay set measures whether it also drives triage. Result: wording moved each leg by about 1 point, within run-to-run noise (numbers in the README).
- Track B (DeepEval judge) skipped: it would repeat what Track A shows.
- Line in the sand, set before the paid run: if v3 does not beat `off` beyond the paired interval on the lay set, `off` stays the default and the negative result is published.
- English only; non-commercial use for now.
- Departure from the plan: W1 compared v1 against v2, but the v2 graph was deleted when its hosting paused, so the legs are `off`, static and v3 (the August v2 numbers stay as reference only).
- Departure from the plan: elicitation coverage was judged by `gpt-4o-mini`, not the expensive judge at a gate, and its second-judge check was misconfigured, so judge reliability is unproven; to be redone under the judge protocol before those numbers are quoted again (agentic-conversation sprint).

### Reference

- Embedding comparison and lay descriptions: `backend/scripts/embedding_eval/README.md`.
- Results (retrieval, triage, elicitation coverage, security): README sections "Symptom Understanding" and "Security". Not repeated here.
- Security review: `docs/security/2026-11-12-security-review.md`.
- Items deferred to a sprint not yet planned: `artifacts/2026-11-14-sprint23-deferred-backlog.md` (local, untracked).

---

## [Sprint 22 — feat/demo-scaling] · Guest Demo Launch — Sprint 3: demo scaling — Closed

**Closed — 2026-10-14.** PR #56 merged into `preview` (`fa4aabb`) after CI went green (the OpenAI SDK pinned below 3); PR #57, emergent routing to ERs only, merged before it (`c58f3c2`). `python-api` and the wait-time worker deployed from `preview`; the four-scenario smoke suite passed on the preview deployment. The load-test mock and staging are stopped, not deleted.

**Started — 2026-10-10 · branch: `feat/demo-scaling`.** Third sprint of the guest demo launch. Goal: 1,000 to 2,000 concurrent chat turns, with numbers that hold up under review. Baseline and profile: Sprint 21 phase 2 (below).

### Scope

- [x] Async chat path: the providers' own async clients instead of the thread pool.
- [x] Facility list encoded once per data version and served as bytes (see Decisions). Includes a fix: `If-None-Match` is matched weakly, so a 304 is returned behind Railway's compressing proxy (0 of 134 conditional requests answered 304 before, 21 of 135 after).
- [x] Facility recommendation and route drawing: cell index, load-aware choice, one route up front, Geoapify budget protection (see Decisions).
- [x] Conversation history and the facility cache out of process memory (history read from the store on every turn); metrics that work across replicas. Horizontal scaling proved with a local Docker Compose test: history kept across replicas, load counters exact, one replica stopped mid-run lost 0.4% of turns. The throughput ratio (1 : 1.52 : 2.16 at 1, 2, 4 replicas) was measured on a laptop, which is the suspected limit; not re-measured on larger hardware.
- [x] Admission control: a busy answer past a server-side threshold, with a waiting state on screen.
- [x] Database pool size chosen from measurement: 5 on a 1 vCPU process. Pools of 10 and 20 lowered throughput (CPU per turn roughly doubled); a control run at 5 reproduced the first result.
- [x] Wait-time read path: in-memory copy on the API plus browser caching (decided 2026-10-10, see Decisions).
- [x] One-hour soak and the chat breakpoint, on the final code (results below).
- [ ] ~~Final tasks: a new `METRICS_BEARER_TOKEN` generated locally, set on `python-api` and staging, registered in Grafana Cloud with its scrape job.~~ Deferred (see below).

### Results (staging, 1 vCPU / 1 GB, one worker, 2026-10-14)

Provider mock calibrated against OpenAI `gpt-4o-mini` (1,935 real turns): mean 1.69 s both, p95 2.54 s real and 2.60 s mock, 51% and 50% of turns ending in a recommendation. Report: `artifacts/perf/2026-10-13-phase5-report.md`.

- **Capacity of one box:** about 35 chat turns a second (2,100 a minute), flat up to about 60 turns in flight, about 16 ms of API CPU per turn. Past that it queues (p95 10.3 s at 250 conversations, 19.6 s at 500) and nothing fails.
- **Admission at 50 turns in flight:** the limit holds; accepted turns stay near the unloaded time up to 2.5 times capacity (p95 3.3 s) and slow to p95 7.1 s at 5 times, where the pool of 5 is the limit (session creation is not behind admission).
- **Soak, one hour at 75 conversations:** 93,322 turns, 0 failed, 1.75% busy answers, p95 2.60 to 2.66 s in every 10-minute window, resident memory 155 MB to 155 MB over the last 30 minutes.
- **The 1,000 to 2,000 target is not met on this box:** it bends near 60 turns in flight. Reaching it needs more processes (several uvicorn workers on a larger box; the Hobby plan allows one replica per service) and the async database pool.

### Spec amendments

- Success criterion 7 (the 27-vignette triage check): dropped from this sprint, a triage evaluation rather than a load test.
- The horizontal scaling ratio was measured locally only (see Scope).
- Railway's Hobby plan allows one replica per service: production scales by box size and uvicorn workers, not replicas.
- Phase 5 was reduced (2026-10-13) to calibration, breakpoint, admission, pool size and soak.

### Deferred

- Phase 5 runs 6 (map path breakpoint), 7 (Geoapify calls per 1,000 guests) and 8 (2 vCPU with 2 workers).
- `python-api` and the demo Postgres to US East.
- A new `METRICS_BEARER_TOKEN` and the Grafana Cloud scrape job.
- After the run: why a larger pool costs CPU (profile first), `AsyncConnectionPool` for the demo database, session creation behind admission, pool 10 against 20 in one session, Upstash plan limits under load, the mock's `/stats` read in the load scripts.
- `VITE_GEOAPIFY_API_KEY` in Doppler and Vercel: kept for now (read-only, negligible).

### Decisions (2026-10-10)

- **Wait-time read path: both layers.** The API keeps the wait-time data in memory and reloads it on a short TTL with jitter, so replicas do not all hit Redis at the same moment. The worker writes a "last successful run" key on every run. Each API instance derives the ETag from that key and sets `max-age` to the time left until that run plus 15 minutes, so an instance started at any moment gives the same answer as the others. The browser caches on those headers.
- **Facility list: encode once per data version, serve bytes.** (1) The version is the facility snapshot plus the worker's last-run key. (2) The response bytes and the ETag are built once per version and kept in memory, in a small bounded cache keyed by the filter combination. (3) Per request: look up the version, compare `If-None-Match`, return 304 or the stored bytes, with no encoding and no hashing. Replaces "serialise once per request"; JSONL, a faster JSON library and protobuf were considered and set aside, since each still encodes per request.

**Facility recommendation and route drawing** (research: `artifacts/research/2026-10-10-nearest-facility-lookup-and-request-batching.md`):

- **No request batching window.** Considered: hold guests for 5 s and resolve them together, as ride-hailing does. Rejected: those platforms batch because a driver is exclusive, which a facility is not; Geoapify's matrix call costs as many credits or more and returns no road shape; and 5 s is added to a step that takes 1 s.
- **Candidate lookup through an in-memory cell index** (`cell → facility ids`, built once per facility snapshot). Why: the scan grows with the number of facilities, the index with the number nearby, so the design holds at 100k facilities.
- **One route up front, the others on demand.** Only the chosen facility is routed; another candidate is routed when the guest selects it, and a mode change is one call. Why: 3 Geoapify calls per guest become about 1, and the vendor's rate limit is the real ceiling. Accepted cost: no road-time comparison across the three on a cold cache. May be revisited. Any calls that remain per guest still run in parallel.
- **Load-aware choice.** Score = estimated travel time + posted wait + a penalty for guests recently sent to that facility, with a random pick among close scores. Why: sending everyone to the shortest posted wait, on data refreshed every 15 minutes, herds them to one place. Applies to routine and moderate only; urgent and emergent always get the fastest appropriate facility. The penalty per guest starts as a configured value per facility type, since there is no real capacity data.
- **Load counters in Redis, without locks.** One counter per facility per minute with an expiry, incremented atomically, one field per server; the load is the sum of the last few minutes. Each server reads a local copy refreshed every few seconds with jitter. Why: shared across replicas with no request waiting on another, and the per-server fields show every replica contributing in the horizontal test. The same counts, by cell, severity and facility type, are kept for a later city-spread view.
- **Travel-time cache in process**, bounded, with a time limit on entries, keyed by origin cell, facility and mode. Why: it only improves the ranking (the drawn route always starts at the guest's real position), so a Redis round trip per recommendation is not worth it.
- **Geoapify budget protection.** A limiter at the plan's rate with emergent requests first; when the budget is spent the guest gets the recommendation with an estimated time and no drawn route. A paid plan is needed for 5,000 guests.
- **Designed, not built:** at 1M daily users, a self-hosted routing engine with matrix calls for ranking and a precomputed cell-to-facility time table.
- **To check as we go:** whether Geoapify's terms allow storing Routing results.

### Also open

- [x] Real-call test of the OpenAI client with gpt-4o-mini: 1,935 real turns in the calibration run, none failed.
- [x] `ANTHROPIC_MODEL`: `claude-haiku-4-5` and `claude-haiku-5-5` both passed a plain and a forced-tool call (2026-10-14); `claude-haiku-4-5` stays pinned by env var on Doppler `stg`, `python-api` and staging.
- [ ] ~~Remove `VITE_GEOAPIFY_API_KEY` from Doppler and Vercel.~~ Deferred (read-only key, negligible).
- [ ] ~~Decide: API and Redis in the same region; box size.~~ Deferred with the US East move and run 8.
- [x] Load-test guest rows deleted from the demo database before the runs, and the 68,276 internal guests of these runs after them; the four non-internal guests, `8fe1df4f` included, are kept.
- [x] Emergent cases go only to facilities with an emergency department (PR #57; demo database fixed and `python-api` restarted 2026-10-14). Before: 16% of a Toronto grid sent an emergent case to a rehabilitation, hospice, psychiatric or surgical site.
- [x] `python-api` settings from the measurements: `DEMO_DB_POOL_MAX=5`, `MAX_TURNS_IN_FLIGHT=50`, `GEOAPIFY_RATE_PER_SECOND=5` (1 vCPU / 1 GB, one worker).
- [x] Provider fallback on for the public demo: `LLM_PROVIDER_CHAIN=groq,anthropic` (Doppler `stg`), so a Groq refusal is answered by Anthropic instead of the busy answer. The proactive token budget per provider is planned: `docs/superpowers/plans/2026-10-14-llm-provider-budget.md`.

---

## [Sprint 21 — feat/demo-user-experience] · Guest Demo Launch — Sprint 2: demo user experience — Closed

**Started — 2026-10-08 · branch: `feat/demo-user-experience`.** Second sprint of the guest demo launch, building on
Sprint 20 (guest sessions, demo database, feedback, deployed smoke test). Two phases: the guest-facing experience,
then performance tracking and measurement. Plan for the second phase: `artifacts/2026-10-08-min-perf-tracking.md`.

### Decisions (2026-10-08)

- No promotion to `main` in this sprint. Railway and Vercel serve the `preview` branch; before real tests the demo domain is pointed at `preview`. `main` is promoted once every demo-launch sprint is done.
- GraphRAG is not put in front of guests. Only its timing hook is added now, so the next sprint measures it without new code. Recreating the Neo4j instance and the LiteLLM gateway spike are side-tracks that never block the scope below.
- Proximity search is fixed in this sprint: `GET /facilities/nearby` has no demo branch and returns 500 (the Supabase function references a missing column), so the radius chips silently show every facility.
- Load tests target the `medicoordai-staging` service and run before any guest gets the link. `/facilities/nearby` joins the workload mix only after the fix.
- Chat load is ramped through several steps until a threshold fails (a breakpoint, not a fixed ceiling); the report states what failed first. The LLM provider for that test is an open decision, taken when it runs: Groq's free tier (30 requests and 8,000 tokens per minute, 200,000 tokens per day) cannot carry it, Groq's next tier up was ruled out (enterprise account, out of scope) and Anthropic tokens were judged too expensive.
- The one-hour soak is in, on the non-LLM mix. Load generator: k6, run from a laptop.
- Recruiting, moderated sessions and reading guest analytics happen after the sprint; they are not dev steps.

### Scope, in order

**Phase 1 — guest experience (one spec, plan and implementation turn)**

- [ ] ~~Baseline read, no code: route latency and error rate, Web Vitals in Sentry, journey timings from message and event timestamps; check the Railway worker count and whether the Grafana push is still live~~ Partly done: before/after snapshots of route latency, error rate and journey timings exist (`artifacts/perf/2026-10-09-1722-before-phase1.md` and later). Web Vitals at p75 from Sentry and the worker-count check: deferred.
- [x] Routing calls moved to the backend with a timeout and a fallback; `VITE_GEOAPIFY_API_KEY` out of the browser bundle
- [x] Real vehicle modes: mode change re-selects among the top candidates and redraws the route; hidden mode buttons re-enabled; mode recorded on the `route_drawn` event
- [x] Mode-change latency measured in the browser (click to route redrawn)
- [x] Proximity search on the demo database (demo branch for `/facilities/nearby`)
- [x] Sandbox links hidden in demo mode (the page already redirects guests)
- [x] End-to-end: mixed filter chips including a radius, mode change and redraw, no sandbox link for guests

Phase 1 as built (2026-10-08): `POST /routes` makes one Geoapify Routing call per candidate in
parallel (Route Matrix rejects the transit mode), so the browser holds the road shape of every
candidate and switching facility needs no request; each mode's result is kept for the current
recommendation. Bus uses Geoapify `transit`. Migration 0005 adds `mode` and `duration_ms` to
`events` and a repeatable `mode_changed` type. Routes have their own guest rate limit (60 per
guest, 180 per IP per 10 minutes). The end-to-end scenarios are written; they pass only once the
branch is deployed. Spec and plan: `docs/superpowers/specs/2026-10-08-guest-demo-sprint2-phase1-design.md`,
`docs/superpowers/plans/2026-10-08-guest-demo-sprint2-phase1.md`.

**Phase 2 — performance tracking and measurement**

- [x] Latency histograms with one shape for the LLM call, routing and the graph call (the last records nothing until the instance is back); LLM outcome counter (errors, 429s); pool stats exported
- [x] Demo pool size from an environment variable (hardcoded to 5 today), default set from the load test
- [x] Rate-limit values from environment variables, defaults unchanged, raised on staging only
- [x] `pg_stat_statements` enabled on the demo database (admin step, needs a restart)
- [x] `/metrics` read directly during tests (Grafana Cloud holds no data yet, see the last item) during tests
- [x] Test A, non-LLM: smoke, average load and breakpoint done; the one-hour soak moved to Sprint 22 and was run there on the final code
- [x] Test B, chat: concurrent turns ramped to the breakpoint
- [x] Profiling protocol (py-spy, or the Sentry profiler if attaching is blocked)
- [x] Web Vitals at the 75th percentile compared with the published "good" thresholds
- [x] Report: environment, mix, one row per load step, breakpoint and first bottleneck
- [x] Latency fix, only if the report or the journey timings show one dominant cost. Done in Sprint 22: wait-time data in memory (`3b6fb16`), facility list encoded once per data version (`53a71ff`), weak `If-None-Match` (`d32fba0`)
- [ ] ~~Fix the metrics push to Grafana Cloud (code done: the push thread is removed and `/metrics` is closed without a token; the Grafana Cloud scrape job is still to create). Found 2026-10-10: the Prometheus store there has never received an API metric (only Grafana's own three alert series in 90 days; "Service down" is firing, the two others are in no-data). The push thread in `backend/observability.py` fails every 30 seconds with `'Response' object is not callable`, and it uses the Pushgateway method against a remote-write URL, which are different protocols. Until it is fixed, `/metrics` read directly (it resets on every deploy) is the only source~~ Deferred: the code half is done, the Grafana Cloud scrape job and a new `METRICS_BEARER_TOKEN` are external setup.

Phase 2 code as built (2026-10-10): application metrics on `/metrics` (LLM, routing and graph
timings, LLM outcomes and tokens, database pool gauges); pool size, pool wait, rate limits and the
LLM timeout from environment variables; an OpenAI provider and an ordered provider fallback behind
`LLM_PROVIDER_CHAIN`, off by default and not to be enabled for guests before the triage vignette
check; k6 scripts for the non-LLM mix and the chat path under `backend/scripts/load/`; chat turns
moved off the event loop (one turn used to stall every other request of the single worker). The
measurement runbook (load tests, profiling, report, Grafana scrape job) is still to run. Spec and
plan: `docs/superpowers/specs/2026-10-10-guest-demo-sprint2-phase2-design.md`,
`docs/superpowers/plans/2026-10-10-guest-demo-sprint2-phase2.md`.

Phase 2 measurements (2026-10-10, staging: 1 worker, 1 vCPU, 1 GB, US West; report in the
git-ignored `artifacts/perf/2026-10-10-phase2-report.md`):

- **Map and routing endpoints:** 0 errors up to 200 requests per second (p50 168 ms, p95 251 ms, CPU 67%). Breakpoint between 200 and 250: at 250 the p95 reaches 790 ms with CPU at 88%, still without errors. Past the limit there is no admission control and latency collapses into an unbounded queue.
- **Profile:** 74.5% of working thread time is one Redis read per map request for wait-time data that changes every 15 minutes (API in US West, Redis in US East). CPU goes mostly to JSON encoding of the 127 KB facility list, serialised twice per request. Neither is changed in this sprint.
- **Chat turns, before the fix:** one turn at a time. About 15 turns per minute whatever the concurrency, turn p50 31 s at 10 concurrent, `/health` timing out, CPU at 1%.
- **Chat turns, after the fix:** turn p50 flat at about 4.2 s from 1 to 40 concurrent, 431 turns per minute at 40, `/health` at 0.21 s, CPU 17%, no busy answer and no failure. No breakpoint reached; the thread pool of 40 is the expected next limit.
- **Open finding:** memory rose from 106 MB to 397 MB during the 13-minute chat run and did not level off. The in-process conversation cache, which never evicts, is the first suspect.
- **Provider fallback** verified with real calls: an invalid Groq key falls through to `claude-haiku-5-5`, visible in the log and in `llm_calls_total`.
- 40 threads and a database pool of 5 are implementation limits, not capacity numbers. Next sprint: async chat path, conversation and facility state out of process memory, admission control with a waiting state in the UI, the wait-time cache, and the soak on the final code.

Carried to Sprint 22 (demo scaling, target 1,000 to 2,000 concurrent chat turns); all done there except the last item, which stays deferred:

- [x] Async chat path: async provider clients and agent.
- [x] Facility list serialised once per request instead of twice (the largest CPU cost in the map profile).
- [x] Conversation history and the facility cache out of process memory (Redis in front of Postgres); metrics that work across replicas. Horizontal scaling is tested locally with Docker Compose, since the Railway plan does not allow several replicas.
- [x] Admission control: a busy answer past a server-side threshold, with a waiting state on screen.
- [x] Database pool size chosen from measurement (5 today).
- [x] Wait-time data kept in memory for a short time instead of one Redis call per map request (decided 2026-10-10: in-memory copy plus browser caching).
- [x] One-hour soak and the chat breakpoint, on the final code.
- [ ] ~~Final tasks: a new `METRICS_BEARER_TOKEN` generated locally and set on both the `python-api` and staging services; how to register it on the Grafana Cloud side, and the scrape job itself, are open.~~ Deferred (same as Sprint 22).

**Exit:** deployed to `preview`, smoke test passing.

### Pending at deploy

- [x] **Migration 0005 on `medicoord-db-demo` — applied 2026-10-09, with the deploy.** A first attempt the same day was rolled back: the migration is not additive (the narrowed unique index on `events` no longer matches the `on conflict` clause of the previous backend, which then cannot write any event row; chat keeps working, events are lost), so it has to go in the same window as the backend deploy.
- [x] **Phase 1 deployed to `preview` (PR #54, merged 2026-10-10 04:03 UTC).** The four smoke scenarios pass against the preview deployment. Events are recorded with their mode, and `mode_changed` rows carry a duration.
- [x] **Before and after snapshots** (`backend/scripts/perf_baseline/run_baseline.py`, reports in the git-ignored `artifacts/perf/`). Small samples from repeated smoke runs, same prompt and location, so indicative only. Recommendation shown to route drawn: median 1.69 s before (n=6, two Geoapify calls from the browser), 1.18 s after (n=10, one `POST /routes`). `POST /routes` mean 651 ms over 15 calls. Mode change to redraw (bike): median 0.76 s (n=5). User message to assistant reply: median about 1.5 s in both, but three of ten replies after the deploy took about 10 s, which is the LLM provider and not routing.
- [ ] ~~Remove `VITE_GEOAPIFY_API_KEY` from Doppler and Vercel (owner).~~ Deferred (read-only key, negligible).

### Side-tracks (do not block the scope)

- LiteLLM gateway one-day spike; ships to guests only if it passes.
- Neo4j: find why the instance was deleted, recreate, repopulate, keep-alive, default left on the static provider, fail-open fallback, internal-only override. Guest-facing random assignment is a later sprint.

---

## [Sprint 20 — feat/guest-demo-core] · Guest Demo Launch — Sprint 1: guest session, demo database, feedback — Closed

**Started — 2026-10-04 · branch: `feat/guest-demo-core`.** First of a multi-sprint demo launch. Goal: a public,
sign-in-free guest demo that produces real user evidence (interviews keep asking "did you get user feedback?",
and sign-in slows our own testing). Scenario: chat → facility recommendation → route drawn on the map. Reference
design: the `fintech-prod` repo's pre-launch demo sprint (guest ids, `DEMO_MODE`, per-guest/IP rate limit,
feedback capture, deployed smoke test). Decisions and the sprint-1 list were worked out in a product-thinker
session; the spec/design session comes next.

### Decisions

- Guest-only, sign-in hidden completely. Ships on `main` behind `DEMO_MODE` (no demo branch); the frontend learns the flag from a `/config` endpoint.
- One metric: % of guest sessions that reach a drawn route (counter-metric: thumbs-down rate). Line in the sand for the first 10 guest sessions: ≥ 60% reach a route and ≥ 5 leave feedback; under 30% reaching a route means fix onboarding first.
- Feedback = thumbs plus free text, stored per guest and turn.
- New Railway Postgres demo database `medicoord-db-demo`, PostGIS-capable template so the later proximity-search feature needs no second migration. Supabase is **not touched** before the demo; leaving Supabase is a later sprint.
- Facilities come from the `facilities_clean` table (the one the backend serves). The Railway worker (`workers/scraper.py`, cron every 15 min) will **dual-write** new facilities and `wait_times` to Supabase and `medicoord-db-demo` until the full Postgres move. The AWS pipeline's EventBridge/Step Functions schedule was never saved, so it only runs by hand and the Railway worker is the live pipeline: the demo database is fed by a one-time load plus the worker, and enrichment/dbt runs stay manual (run against both databases when needed). Note: The enrichment script is ported to Geoapify (since Google Places expired), but Geoapify doesn't cover all initial attributes Google Places added (e.g. `business_status`). We will look for a replacement later.
- Chat text kept 30 days (purged on new-guest arrival), feedback and event rows kept, no raw IPs stored; the data-disclosure page is updated to match.
- LLM stays Groq with the existing direct SDKs in this sprint.

### Phase 0 — data foundation (first, before the spec session)

Agreed 2026-10-05. The Railway worker is the live pipeline and its wait-time data is currently wrong (provincial hospitals averaged onto unrelated Toronto facilities, wait times written to non-hospital rows, expired Google Places key), so it is fixed and observed first; the rest of the sprint builds on it.

1. **Done 2026-10-05:** minimal schema deployed on Railway `medicoord-db-demo` (PostgreSQL 18.6) through Alembic (`migrations/postgres/`, revisions `0001`–`0003`, rehearsed on a local throwaway Postgres 18 first). One `facilities` table in the cleaned shape (provider-neutral `place_id`, `weekday_hours` kept as text, no PostGIS yet) and a one-row-per-facility `wait_times` (no history) that can only reference hospital-category facilities, enforced by a composite foreign key. Two least-privilege roles (backend: read-only; worker: insert facilities, upsert `wait_times`; neither can delete, truncate, create objects or update facilities) with RLS enabled and explicit per-role policies. Driven by `backend/script.demo.local.sh` (git-ignored, reads `backend/.env.demo.local`). Facility load done the same day with `backend/scripts/demo_seed/seed_facilities.py` (`seed export` reads Supabase over REST into untracked `artifacts/demo-seed/`; `seed load` is an idempotent upsert on id, rehearsed locally first): 308 rows (35 hospitals, 99 ambulatory, 174 residential), Supabase ids preserved, place ids shared by several facilities (an artefact of the old Google lookup) kept only on an unambiguous hospital row.
2. Fix the whole wait-time worker (`workers/scraper.py`):
   - Google Places removed from the worker (the API key expired). **The worker no longer creates facilities** (decided 2026-10-05): a scraped name is never turned into a facility, because a geocoder guess is the riskiest step; the few genuinely missing Toronto hospitals (e.g. Birchmount) are added with the manual Geoapify enrichment script (restored from `stash@{0}`, to be ported to the demo database). `GEOAPIFY_API_KEY` stays set on the services for that script.
   - Three independent sinks, each a single batched write: demo Postgres (one `unnest` upsert), Supabase (one POST), Redis (one pipeline). A failing sink never blocks the others, is reported to Sentry, and makes the run exit non-zero (the worker had no alerting before). Each service reads its own connection string, `POSTGRES_DB_URL_APP` / `POSTGRES_DB_URL_WORKER`, set in Doppler (a Doppler sync limit prevents a worker-only config, so both services receive both).
   - Matching: a scraped name must share all its distinctive words with exactly one hospital (Jaccard ≥ 0.6, clear lead over the runner-up) or be in the reviewed alias file `workers/hospital_aliases.json`; one value per source per facility. Replaces the fuzzy match that mapped e.g. Kingston/Brantford/Hamilton General onto Toronto General.
   - **ERstat "Predicted" ranges are kept, flagged** (decided 2026-10-05; it replaces the first decision to ignore them, reversed after a dry run at 07:00 Toronto time showed ERstat with 47 live, 95 predicted and 35 no-data rows out of 177, and only 4 of the 16 matched Toronto hospitals with a live wait). Migration `0003`: `wait_times.predicted boolean`, `wait_minutes` nullable (NULL, never 0, for a predicted range), `raw_wait` holds the display text (`45m–2h`), and a check keeps the two shapes from mixing. Live data always beats a predicted range and is never averaged with it. NULL minutes already pass every wait filter in the backend. The Supabase sink receives live rows only (its schema is left untouched); Redis gets everything, with a `predicted` flag.
   - `wait_times` growth bounded: one row per facility in the demo database (upsert); Supabase keeps inserting history, hospitals only, until the Postgres move.
   - One-time cleanup of the bad data: wait-time rows for non-hospital facilities in Supabase and the Redis hash, and the `scraper:unresolved_places` Redis set.
3. **Deferred (decided 2026-10-07):** first real run of the rewritten worker and its three-sink check happen when the code is merged to `preview` and the Railway worker is redeployed, after sprint 1 is done. Until then the old worker keeps running on Railway. The one-time bad-data cleanup was already run; re-run it right after the redeploy in case the old worker contaminated the data again.
4. **Done 2026-10-05:** Geoapify gap-fill script ported to demo database (`enrich_facilities_geoapify.py`). Executed remote apply to fill missing `phone`, `weekday_hours`, and `place_id`. 11 matched, 122 rejected by strict Jaccard/proximity checks to prevent bad overwrites.
5. Then the spec/design session and the rest of sprint 1.

### Scope (sprint 1, in order)

- [x] Spec/design session: `/app` 404 (likely Vercel routing), pipeline-to-demo-database feed
- [x] Railway Postgres (PostGIS-capable) with a restricted app role; schema for facilities, `wait_times`, `guests`, guest-keyed `sessions`/`messages`, `feedback`, events
- [x] (Phase 0) One-time facility load from Supabase; worker dual-writes to Supabase and the demo database
- [x] (Phase 0) Worker rewrite: strict hospital-only matching, one name per facility, predicted ranges flagged, bounded `wait_times`, batched sinks, Sentry alerts, bad-data cleanup (built, tested, and run for real at close-out; see below)
- [x] Expose `raw_wait` and `predicted` through the API and show the range on the front (the API returns only `wait_minutes` today)
- [x] Backend data layer on the new database (real driver replaces the REST helpers)
- [x] Guest identity under `DEMO_MODE`; profile lookup skipped for guests
- [x] Frontend: `/config`, no sign-in UI/onboarding/route guard for guests, `/app` fixed
- [x] "Use downtown Toronto" when geolocation is denied or outside the city
- [x] Hide bike/bus modes until sprint 2 (their ETAs are multipliers, not real routes)
- [x] Rate limit per guest (10) and per IP (30) per 10 minutes; clear "busy" message on 429 and LLM quota errors
- [x] Feedback UI (thumbs + free text) on the recommendation message
- [x] Minimal events: session started, recommendation shown, route drawn; internal-tester marker on guest rows
- [x] Starter prompts, visible not-medical-advice/911 notice, updated disclosure page, 30-day chat-text purge
- [x] Delete the hardcoded Geoapify key file (`webapp/src/Menucomponents/utils/geoapify.ts`, no importers; the live code reads `VITE_GEOAPIFY_API_KEY`). Rotation skipped (decided 2026-10-08): the key is read-only and the risk negligible
- [x] Deployed Playwright smoke test: landing → starter → chat → recommendation → route drawn → feedback
- [x] Update `CLAUDE.md` (Supabase "non-negotiable / out of scope" lines) and this changelog


**Closed 2026-10-08 (PR #52 merged to `preview`).** Verified on the preview deployment:
- Migration 0004 was already on `medicoord-db-demo`; the grants and RLS verify passed on all seven tables for both roles. `DEMO_MODE=true` is on the Railway API service (`/health` and `/config` report demo mode, `modes_enabled: ["car"]`).
- Deployed smoke test passed against `https://medicoordai-git-preview-nkops-projects.vercel.app` (landing → starter → recommendation → route drawn → feedback, `/events` and `/feedback` 204). Its guest row was marked `is_internal`.
- First real run of the rewritten worker (16:32 UTC): 16 of 35 hospitals matched (4 live, 6 predicted), wrote 10 rows to demo Postgres, 4 live rows to Supabase, 16 to Redis; no sink failed.
- Bad-data cleanup re-run with `--apply`: 7,609 non-hospital Supabase `wait_times` rows, 30 Redis hash fields and the `scraper:unresolved_places` set removed; a second dry run finds nothing.
- Geoapify key rotation skipped on purpose (read-only key). Not yet done: promote `preview` to `main`, and watch the first 10 guest sessions against the line in the sand above.

### Known and accepted until the Postgres move

- On Supabase, `wait_times` and `facilities_clean` have RLS off and `anon` has write grants, so anyone with the public anon key can modify them via REST. Left as-is on purpose; resolved by the move to raw Postgres.
- `GET /facilities/nearby` errors in production (`nearby_facilities()` references a `coordinates` column that does not exist on `facilities_clean`) and nothing calls it. Proximity search stays a core feature, out of this sprint.

### Next sprints in this demo launch (not this sprint)

- **Sprint 2:** real vehicle modes (all Geoapify modes, mode change re-selects among the top candidates, latency work), moderated test sessions.
- **Sprint 2 or 3 — LLM gateway:** self-deployed **static** LiteLLM proxy as its own Railway service (`config.yaml`, no Postgres/Redis, pinned image digest, private network only; the API holds only the proxy URL and master key; primary and fallback as separate model names; one retry layer). It ships to guests only after a one-day spike passes (tool tests and the 27-vignette harness through the gateway on both providers, forced Groq 429 and `tool_use_failed`, proxy memory measured on Railway). Rollback is the existing `LLM_PROVIDER` flag. Not the Railway one-click template (DB-backed, floating tag).
- **After the demo:** the `GRAPH_RAG_PROVIDER` improvement sprint; Supabase → raw Postgres move.

---

## [Sprint 19 — feat/symptom-understanding-v2] · Symptom Understanding v2 — GraphRAG, Metrics, Case Study — Closed

**2026-07-25 → 2026-08-30 · branches: `feat/symptom-understanding-v2` + 3 sub-branches, merged to `preview` via PR #47.** Blocked 2026-07-25 pending SNOMED CT Affiliate License approval, unblocked 2026-07-28 (approved within 3 days; a separate Canada Health Infoway acquisition secured the Canadian Edition specifically). Scope grew twice past the original plan (full list at the bottom of this entry) — an independent end-to-end triage eval, and a retrieval-fairness re-audit — and the build needed two rounds of review pushback before it was mergeable. Full detail lives in the commit history and the plan docs referenced below; this entry is a summary, not a day-by-day log.

### Delivered — KG pipeline

- Follow-up-question corpus gap (588/590 placeholders) closed by merging a dormant internal CTAS dataset via a new indicator-override pass — 0 placeholders remaining, 591 red flags
- RF2 → Neo4j ingestion (`load_rf2.py`, `seed_red_flags.py`, `anchor_mapping.py`), redesigned after hitting AuraDB Free's undocumented 200,000-node cap. Final graph: 31,327 concepts / 126,816 descriptions / 50,351 `IS_A` / 566 red flags / 566 follow-up questions, all 154 curated anchors backed by loaded data
- `Neo4jSnomedProvider` wired behind the same interface v1 uses via `GRAPH_RAG_PROVIDER=neo4j`; default stays `off`, zero behavior change for real users
- Prompt-injection regression suite added as a real CI gate, not just a local one

### Delivered — Evaluation (scope extended twice)

- **Extension 1 — an end-to-end triage harness, not in the original plan.** The original "evaluation protocol" scope item only measured isolated retrieval quality (Track A/B below) — it couldn't say whether the graph context actually changed a triage outcome, which is the question that determines whether v2 was worth building. Added a 27-vignette, 4-metric CTAS end-to-end triage eval (`backend/scripts/symptom_eval/` — confusion matrix, elicitation coverage, information gain, ablation), including a per-vignette checkpointing fix after a Groq daily-quota exhaustion mid-run, and a prompt fix after 4 unconscious/pre-verbal patients were generated as first-person narrators.
- **Extension 2 — a retrieval-fairness re-audit.** The first Track A/B comparison turned out to rest on a stale, pre-fix hit-rate and on scenario text drawn from v1's own alias vocabulary — not an actually fair comparison, just a disclosed bias nobody had controlled for. Re-ran Track A/B, added a vocabulary-neutral control set, and split hit-rate from recall so a coverage failure and a ranking failure can't be confused with each other.

### Results

| Metric | v1 (static) | v2 (neo4j) |
|---|---|---|
| Track A retrieval hit-rate | 100% (20/20)* | 35% (7/20) |
| Track A recall | 100% | 35% |
| Track B faithfulness | 96.2% | 100% |
| Track B contextual precision | 89.6% | 33.7% |
| Track B contextual recall | 100% | 33.3% |
| Task 13 end-to-end triage accuracy (27 vignettes) | 51.9% | 66.7% (vs. 63.0% no graph) |

*v1's near-perfect score is a vocabulary-overlap artifact: on a vocabulary-neutral control set, both providers scored 0/10 — neither does real semantic retrieval today, both do literal substring matching against different vocabularies. v1 wins every isolated retrieval metric yet is the worst end-to-end performer of the three triage legs (worst under-triage rate too); v2 edges out both alternatives end-to-end despite weaker retrieval numbers. Retrieval quality and end-to-end triage outcome are not the same axis. Full mechanism discussion and methodology live in the two case studies below.

**Neither result is conclusive on its own.** Retrieval quality is weak and non-semantic for both providers, and v2's end-to-end edge over no graph at all (66.7% vs. 63.0%) is one flipped case out of 27 — inside the noise floor for this sample size. Read together, this says the symptom-understanding system needs further improvement before either retrieval mechanism can be called validated, not that v2 has won; that improvement work is explicitly carried into a later sprint (see `### Deferred` below), not silently dropped.

### Delivered — Case studies

- Two new `/for-engineers` entries, tagged `#Draft`: "Symptom-Understanding Retrieval" (architecture) and "Fair Retrieval Evaluation" (methodology + the table above) — substantially deliver the sprint's original reasoning-doc and case-study scope items
- Left in draft pending a production-`GRAPH_RAG_PROVIDER`-default confirmation against the live deployed config, and an internal decision on further external publishing (deferred, not cancelled — the numbers are durably recorded either way)

### Post-review fixes

- Whole-branch review returned "ready to merge, with fixes, not clean": 2 Critical findings (a per-request Neo4j connection leak; ~154 sequential queries per message) and 12 Important findings, including the PART_OF/cross-symptom-cluster layer — the design's own stated reason v2 exists — never having been built
- First fix wave closed both Criticals and 5 Important findings, but introduced 2 regressions of its own; a second, targeted re-verification pass corrected those plus 2 more issues a diff-only review would have missed
- Live Neo4j reseed and a final structural test (Layer 1/2 write isolation) closed the review's remaining tracked items

### Deferred to a future symptom-understanding-improvement sprint

- Full PART_OF/cross-symptom-cluster authoring beyond one pilot cluster
- Entity-linking precision suite beyond 3 pilot anchors
- The remaining 7 Important review findings not recovered during the fix waves

Planned direction for that sprint, not yet scoped or started:

- Graph reconstruction/rebalancing to close the cluster gap above — the single-pilot-cluster limitation is itself hindering retrieval, not just an incomplete-authoring gap
- A real semantic-understanding layer for both v1 and v2 — today both are literal substring matchers over different vocabularies, which is what the vocabulary-neutral eval result exposed
- Removing the remaining blockers on the eval methods themselves (elicitation coverage and the other Task 13 metrics, the entity-linking precision suite) so a future run is more informative than this one

**Closed 2026-08-30** via PR #47 to `preview`.

Original scope:

- **v2 build**: Neo4j GraphRAG behind the same `GraphContext` interface as v1, built as an
  internal/demo capability for the engineering case study. Severity classification stays
  identical across every path, always.
- **Switch mechanism**: factory function mirroring `get_llm_client()` (`LLM_PROVIDER`
  pattern), selecting between v1 and v2 behind the same `GraphContext` interface. Default
  routes every request to v1; v2 reachable via the same flag for internal/demo use.
- **Reasoning doc**: short write-up of why both retrieval paths exist and how the switch
  works, for reuse in the case study and in interviews
- **Evaluation protocol**: brief, industry-standard RAG eval metrics applied to both paths,
  plus a shared groundedness check so v1 and v2 are compared on the same scale
- **Case study**: brief outline for a new `/for-engineers` entry on symptom-understanding
  retrieval

Out of scope: exposing v2 as a correctness upgrade over v1 to end users, until a genuine
technical trigger for it is real (not scale/file-size alone).

---

## [Sprint 18 — feat/symptom-understanding-v1] · Symptom Understanding v1 — Static CTAS Retrieval — Closed

**2026-07-20 → 2026-07-24 · branch: `feat/symptom-understanding-v1` · merged to `preview` via PR #43**

Scope:

- `backend/graph/symptom_context.py` — `get_symptom_graph_context(user_message) -> GraphContext`,
  a `Symptom -> RedFlag -> FollowupQuestion` lookup (alias/substring match, no embeddings, no LLM
  extraction), content authored from CTAS (Canadian Triage and Acuity Scale), stored as a static,
  git-reviewed file, loaded at process start
- CTAS 5-level → app's 4-level (`routine|moderate|urgent|emergent`) mapping as an explicit,
  reviewed design decision, not left implicit in seed content
- `backend/llm/prompts.py::build_graph_context_block()` — fenced "reference data, not
  instructions" block, same security posture as `build_medical_context_block`
- One new call site in `LLMAgent._build_messages()` — zero changes to `_run`,
  `_handle_triage`, `_generate_grounded_response`, or any tool schema
- `GRAPH_RAG_ENABLED` feature flag (default off at merge, default on once seed content is
  reviewed) — a quality improvement for every user
- A cheap in-process pre-check to skip lookup on turns that can't contain a symptom
  ("yes", "it started yesterday")
- Instrumentation for match misses/low-confidence matches — the passive signal that would
  eventually justify Sprint 19's v2 scope

Out of scope: graph-based retrieval, the v1/v2 switch mechanism, evaluation harness, case
study — all Sprint 19.

---

## [Sprint 17 — feat/system-evaluation] · System Evaluation — Production Metrics for Case Studies — Closed

**Started — 2026-07-09 · branch: `feat/system-evaluation`**

### Priority rationale

Flagged high priority in the Week (06) plan: the 3 published `/for-engineers` case
studies read as marketing copy without real numbers behind them. This ties directly
into Content Pipeline Post B (GraphRAG deep-dive), which needs real evaluated metrics
to be credible to recruiters/investors.

### Scope

Pull live production metrics for each of the 3 case studies and publish them into the
case-study copy, replacing any illustrative/placeholder numbers:

- `two-pass-tool-orchestration-symptom-triage` — triage latency (Pass 1 tool call +
  Pass 2 grounded response), tool-call success rate
- `haversine-proximity-severity-gated-eligibility` — facility count, eligible-facility
  filter rate, ranking latency
- `two-tier-facility-state-cache-redis-wait-times` — cache hit rate, Redis wait-time
  row count, Supabase-fallback rate

No real production traffic exists yet, so numbers come from simulated load against
`preview` (never `main`), not live users: JMeter for the stateless routing/cache case
studies (2 and 3), a Python script for the stateful multi-turn triage conversations
(case study 1) feeding a separate offline DeepEval pass. Two-phase per case study —
(A) instrumentation/logging ships and runs first, (B) evaluation + publish happens
once a collection window has real data — not one combined diff.

Transparency requirement: each published update states not just the metric but the
methodology/protocol behind it (what was measured, how, sample size, environment,
date) — same honesty standard the case studies already hold for `METRIC PENDING`.
Numbers measured under simulated `preview` load must say so, not imply live prod
traffic.

### Process

```
Phase A — Instrumentation        Verify                Phase B — Run          Publish
  build + deploy logging/    →   smoke-test on   →   execute full simulated → human review →
  counters/shadow-calls to       preview: manual      load (JMeter for CS 2   caseStudies.ts
  preview per case study         requests + check     & 3, Python+DeepEval    result +
                                  Grafana/Loki/         for CS 1) through a     methodology,
                                  Sentry land the        collection window,     replace
                                  right values before     compute metrics        METRIC PENDING
                                  trusting any data
```

1. **Phase A — Instrumentation**: ship the logging/counters/shadow-calls per case study
   (design/plan below, one per case study), deploy to `preview`.
2. **Verify**: before trusting any data the instrumentation produces, confirm it's
   actually correct — small-batch manual requests against `preview`, inspect the
   existing Grafana/Loki/Sentry stack (Sprint 5) to confirm counters and log fields
   land with the right values, and a minimal unit test per new branch (the 3-way
   Redis/Supabase/failure path, the facility-fact regex check) so a broken branch fails
   loudly instead of silently producing wrong numbers later.
3. **Phase B — Run**: once instrumentation is verified, execute the full simulated
   load (JMeter for case studies 2 and 3, Python + offline DeepEval pass for case
   study 1) against `preview`, let it run through a collection window, gather metric
   values and methodology notes (sample size, environment, date).
4. **Publish**: human review of the numbers and methodology, then update
   `caseStudies.ts` — replace `METRIC PENDING` with the reviewed result and the new
   methodology block, update the "Pending" badge in `EngineeringCaseStudyPage.tsx`.

### Out of scope

- New case studies or new content sections
- Sprint 9's prompt evaluation (DeepEval) — separate, still Planned

### Delivered

**Closed — 2026-07-14.**

- Case study 1 (`two-pass-tool-orchestration-symptom-triage`): two independent evaluation tracks, published as Track A / Track B — an online deterministic groundedness check (0 hallucinated facilities / 106 checks / 100%) and an offline DeepEval Faithfulness LLM-as-judge pass (0.956 mean score, 96.6% pass rate, 89 facility-grounded responses). Deviates from the originally scoped metric (triage latency + tool-call success rate, never measured) in favor of groundedness/faithfulness — the more direct measure of this case study's own stated risk (hallucinated facilities), a conscious pivot made during Phase B, not silent drift.
- Case study 2 (`haversine-proximity-severity-gated-eligibility`): 1.21 km average routing error across 30 shadow-call samples, measured via the new `routing_shadow_error_km` Prometheus summary metric.
- Case study 3 (`two-tier-facility-state-cache-redis-wait-times`): 100% cache hit rate across 300 wait-time reads under a sustained read burst.
- Load generation for Phase B ended up as a `concurrent.futures.ThreadPoolExecutor`-based Python script (`backend/scripts/routing_shadow_eval/`, `backend/scripts/cache_load_eval/`), not JMeter as originally planned — JMeter wasn't installed when Phase A's Verify stage needed a quick multi-request batch, and the ad hoc thread-based approach that unblocked Verify was kept and formalized for Phase B rather than introducing a new tool, since the actual need (request-volume for sample diversity against a free-tier backend) doesn't call for a dedicated load-testing tool's concurrency/throughput reporting.
- Task 5's real-backend verify run surfaced and fixed a genuine bug: `wait_times_cache_outcome_total`'s `supabase_fallback`/`total_failure` labels are absent from `/metrics` entirely until first incremented (a Prometheus Counter quirk), which crashed the CS3 load script's stat computation on a backend that had only ever served `redis_hit` — fixed to treat an absent label as a legitimate zero.
- Eval backend for this closeout ran on Railway (`medicoordai-staging-production.up.railway.app`), not Render as originally scoped — infra choice made mid-sprint, no impact on methodology.
- Sprint 9's separate prompt-evaluation DeepEval work (premature-classification rate) remains out of scope, as originally stated.

---

## [Sprint 16 — feat/onboarding-consolidation] · Onboarding Flow Consolidation — Closed

**2026-07-07 → 2026-07-09 · branch: `feat/onboarding-consolidation`**

### Scope

Desktop (`GettingStartedModal`) and mobile (`SetupPage`) previously duplicated the same
location + emergency contact form with diverging code and inconsistent trigger behavior
(mobile onboarding wasn't auto-shown on first login). GPS and push permission handling
also lived as separate, unrelated app-wide popups with no persisted state. This sprint
unified both platforms onto one shared step flow (Location → Push → Emergency Contact →
Medical Profile), added `push_enabled`, `auto_alert_opt_in`, and medical fields
(`allergies`, `conditions`, `blood_type`, `medical_chat_opt_in`) to `profile`, wired
opted-in medical info into the triage chat context server-side, and updated the privacy
pages to disclose the new data collection. Automated emergency-contact alert sending is
explicitly deferred to a follow-up spec (opt-in is captured now, sending is not built).
Migration `013_profile_onboarding_extensions.sql` applied 2026-07-09.

### Post-review fixes (applied 2026-07-09, from `/code-review high` on the workflow-integration diff)

10 findings, all CONFIRMED. Fixes: `remove_device` now scopes deletion to the caller's own
OneSignal subscriptions (was an unscoped IDOR); removed the duplicate `OnboardingOverlay` trigger
in `Home.tsx`; `SetupPage`/`OnboardingWizard` now navigate away after a successful finish instead of
stalling on the last step; onboarding text fields no longer trim mid-keystroke (trim moved to submit
time); swallowed profile-fetch exception in `chat.py` now logged; `ProfilePage`'s optimistic device
removal now rolls back and surfaces an error on failure; re-added the GPS-clear-on-signout effect to
`Home.tsx`; OneSignal calls in `notifications.py` offloaded to a threadpool; deduplicated the
triplicated `email → display name` helper into `webapp/src/lib/formatDisplayName.ts`.
Full findings: `docs/superpowers/reviews/2026-07-09-onboarding-flow-consolidation-review.md`.

### Post-review fixes, round 2 (applied 2026-07-09, from a second `/code-review high` re-review)

10 more findings, all verified (6 via dedicated verifier agents, 4 self-verified). Two CRITICAL:
patient-supplied `allergies`/`conditions` were concatenated raw into the trusted LLM system
prompt with no isolation — a prompt-injection path that could suppress correct emergency
classification; now wrapped in explicit `<patient_provided_medical_context>` delimiters with an
instruction to treat the content as inert data. Separately, `useProfile()` has no shared state
across component instances, so the desktop non-dismissible onboarding overlay never dismissed
itself after a successful submit — `useProfile` gained a `refetch()`, threaded through
`OnboardingOverlay`'s new `onComplete` prop. Also fixed: `ProfilePage`'s Save button could submit
blank/default state if clicked before the initial profile fetch resolved; `chat.py`'s per-message
profile fetch still wasn't offloaded to a threadpool; `useNotificationPermission` now subscribes to
the Permissions API so granted-state stays in sync across hook instances instead of going stale;
`ProfilePage`'s device-list effect keyed on the `user` object reference (refetched on every token
refresh) instead of `user?.id`; extracted shared `_onesignal_credentials()`/`_onesignal_request()`
helpers and added real Pydantic response models to `notifications.py`; deduplicated the
trim-or-null and AI-assistant-opt-in-copy logic that had drifted into two/three copies.

### End-to-end validation (2026-07-09, Playwright against local dev servers + disposable Supabase test accounts)

Full desktop and mobile onboarding → profile → chat journeys driven live. Confirmed: the desktop
overlay-dismissal fix (completed wizard correctly hands off to the next popup instead of sticking);
the mobile `/setup` → `/app` redirect; mid-keystroke trimming is gone (multi-word input survives
keystroke-by-keystroke typing); all onboarding fields round-trip correctly through Supabase into
`ProfilePage`; the profile save flow persists edits; the chat/triage flow completes cleanly with the
medical-context fetch and prompt-injection guard both in place, no backend exceptions. Found and
fixed one additional bug live: the desktop `UserMenu`'s "My profile" link still pointed at `/setup`
instead of `/profile`, sending a fully-onboarded user back through the entire wizard — missed by both
review passes since `UserMenu.tsx` wasn't touched by the sprint's diff.

---

## [Sprint 15] · Graph RAG (Knowledge Graph) — Rejected

**Rejected 2026-07-20.** Original sequencing note ("next priority after Sprint 14") went
stale — Sprints 16, 17, and two unlogged SEO sprints shipped first. Scope was never
detailed beyond the `project_kg_intent` pointer (KG for grounding LLM follow-up
questions/symptom understanding, not diagnosis; Canadian sources preferred), which still
holds and carries forward into Sprint 18/19 below. Superseded by a validated two-track
plan (static lookup first, graph-based retrieval as a later, separately justified track).

---

## [Sprint 14a — feat/advanced-filtering] · `/for-engineers` Case Study Rewrite — Closed

**2026-07-01 → 2026-07-02 · branch: `feat/advanced-filtering` (same branch as Sprint 14, unrelated scope)**

### Delivered

- Design spec written for a grounded rewrite of the `/for-engineers` case studies (`docs/superpowers/plans/2026-07-02-engineering-case-study-rewrite.md`)
- Engineering case-study content extracted into a shared typed module, decoupled from page components
- `CaseStudy` schema extended; all 3 case studies rewritten to be grounded in real code (not illustrative/placeholder copy)
- Case-study filter, emphasis-split, and date-format helper utilities added
- `/for-engineers` rebuilt as a filter-rail case-study index page
- `/for-engineers/:slug` case-study detail page added
- Hand-drawn Excalidraw-style diagrams added for all 3 case studies
- `/for-engineers` navbar aligned with `/for-investors` page style

### Notes

- Content is static (no Supabase table) — deliberate decision, revisit only past ~15–20 entries or if a non-engineer editor workflow is needed
- Not yet merged to `preview` — rides along with the rest of `feat/advanced-filtering`

---

## [Sprint 14 — feat/advanced-filtering] · Backend Update — DB Migration + Filtering — Closed

**2026-06-26 → 2026-07-05 · branch: `feat/advanced-filtering` · merged to `preview` via PR #28**

### Completed

- DB migration: switched backend queries from `facilities` to `facilities_clean`
- Column aliases in SQL (`facility_id→id`, `facility_name→name`) keep API contract stable
- Silent `is_operational=true` filter — permanently closed facilities never returned
- `phone`, `business_status`, `weekday_hours` now included in `GET /facilities` response
- `weekday_hours` JSON-parsed on backend; frontend always receives `string[]`
- `shared/types.ts` `Facility` interface extended with `phone`, `business_status`, `weekday_hours`
- `hoursUtils.ts` — `isOpen24h` and `isOpenWeekends` pure functions with assertion tests
- Facility popup: real phone (tel: link) and today's hours; "Hours unavailable" when empty
- Map filter chips: "Open 24/7" and "Open weekends" — additive, wired to `hoursUtils`
- Facilities with unknown hours (empty `weekday_hours`) always pass active filters

### Completed — Proximity Search

- PostGIS `ST_DWithin` + `ST_Distance` on `facilities_clean`, `GET /facilities/nearby` endpoint accepting `lat`, `lng`, `radius_km`
- Tap/click on map places a location pin and triggers proximity search from that point (desktop + mobile), 3-tier anchor priority (`useAnchor`)
- Frontend renders distance-sorted results via `useProximitySearch`

### Completed — ER Wait Time Background Worker (carried over from Sprint 12)

- Railway worker built: cron scraping ERstat + howlongwilliwait.com, `wait_minutes` filter added to `/facilities` and `/facilities/nearby`
- Cache-aside read path: Redis first, Supabase RPC fallback
- Migrated off `supabase-py` to direct PostgREST/GoTrue REST calls across auth, chat, and facilities services (unscoped bonus — simplifies the wait-time RPC fallback path)
- Deployed to Railway as a native cron service (`workers/railway.toml`, `*/15 * * * *`), not an in-process APScheduler loop — `APScheduler`/`flask` deps commented out in `workers/requirements.txt` pending removal
- Verified end-to-end via production run log (2026-07-05T03:08Z): 380 facilities loaded, 234 hospitals scraped across both sources, 162 matched + 1 newly created, 26 rows inserted to `wait_times`, 58 fields updated in Redis — no errors, run completed cleanly

### Post-review fixes (applied 2026-07-01, same day as `/code-review high`)

- Auth middleware no longer swallows non-401 failures (e.g. Supabase outage) as anonymous — re-raises as the original status
- Scraper distinguishes transient lookup failures from permanent non-matches — no more permanent blacklisting on a flaky request
- Place-id dedup reuse now also written to the negative cache, negative-cache keys normalized, dedup-reuse counted separately from fuzzy matches in logs
- Wait-time Redis writeback batched into a pipeline instead of one round-trip per facility
- Stray leading underscore in `migrations/010_nearby_facilities_rpc.sql` fixed (was causing `/facilities/nearby` 400s in production)

### Post-review fixes (applied 2026-07-05, from `/code-review high` + security review on PR #29)

- Security review: no HIGH/MEDIUM vulnerabilities found — clean
- Map "Wait Time" filter dropdown was fully wired in the UI but never filtered anything; now filters via `meetsWaitTimeFilter` against each facility's already-annotated `wait_minutes`
- Map "Open Now" toggle was likewise inert; added `isOpenNow` (with overnight-range handling) and wired it into the facility filter
- Scraper no longer permanently blacklists a scraped name the first time it dedup-resolves to an existing facility via Google Places — that was silently stopping wait-time updates for that facility forever once `facilities_clean` lag masked the fuzzy match
- Scraper's `resolve_unmatched_facility` now normalizes typographic Unicode in `weekday_hours` (matches `repopulate_facilities_clean.py`'s existing normalization), so scraper-created facilities don't get garbled hours strings
- `verify_token` no longer crashes with an unhandled `AttributeError` on a non-dict GoTrue response — now treated as an invalid token (401)
- `get_wait_minutes_map` parses each Redis hash entry independently — one malformed value no longer discards every other facility's good wait-time data for the request
- Scraper's Supabase wait-time insert failure no longer prevents the independent Redis publish step from running
- `/facilities` and `/facilities/nearby` now offload their blocking Redis/Supabase calls to a threadpool (`run_in_threadpool`) instead of blocking the async event loop
- Deduplicated the proximity radius option list (`MapPanel.tsx` dropdown vs. `useProximitySearch`'s `RADIUS_MAP`) into a single shared `PROXIMITY_OPTIONS` constant, removing a dead unreachable `'50 km'` entry
- Frontend test runner (`vitest`) properly wired for the first time — `webapp/package.json` had no `test` script or `vitest` dependency despite `hoursUtils.test.ts`/`useAnchor.test.ts` already existing and unrunnable
- Full plan: `docs/superpowers/plans/2026-07-05-pr29-code-review-fixes.md`

### Remaining before this branch merges to `preview`

- [x] Add CI repo secrets for the backend test job: `SUPABASE_URL`, `SUPABASE_SERVICE_ROLE_KEY`, `UPSTASH_REDIS_URL`
- [x] Apply `migrations/012_latest_wait_times_rpc_add_fields.sql` in the Supabase SQL editor (adds `raw_wait`, `source` to the `latest_wait_times()` RPC)
- [x] Merge `feat/advanced-filtering` → `preview` (PR #28)
- [x] Deploy the ER wait-time worker to Railway, verify end-to-end (cron → scrape → upsert → cache invalidate → frontend read)

### Deferred

- Wait-time worker optimization: `resolve_unmatched_facility` calls Google Places sequentially for every unmatched scraped name (~22s for 57 names in the verification run) — parallelize with `ThreadPoolExecutor`, same pattern the pipeline's `places-enricher` Lambda already uses (Sprint 12), if the unmatched count grows enough to crowd the 15-min cron interval

### Production promotion

- PR #29 open: `preview` → `main`, covers Sprint 13 (UI/product reframe), Sprint 14 (this sprint), and Sprint 14a (case-study rewrite) — awaiting final human review before merge

---

## [Sprint 13 — ui/redesign] · UI / Product Reframe — Closed

**2026-06-22 → 2026-06-25 · branch: `ui/redesign` · merged to `preview` via PR #27**

### Delivered

- Stratum/Aura design system tokens — color ramp, typography, spacing, severity palette
- Landing page at `/` presenting product value — animated hero, interactive search, feature sections
- Privacy policy, cookie management, and user data disclosure legal pages
- `/for-investors` and `/for-engineers` audience pages with system flow diagrams
- Plus Jakarta Sans font stack across all public pages
- Web app re-skin: map+chat shell, WebNavBar, LoginModal, GettingStartedModal, footer
- Mobile re-skin: top bar, Navigation Dock, map tab, AI assistant tab, DrawerMenu, BottomSheet
- New mobile component suite for redesigned mobile shell; 6 retired components deleted
- MobileNavBar replaced in SetupPage; breakpoint hook updated
- SEO meta tags, FAQ structured data, `llms.txt`
- Sandbox auth gate, `/sandbox` route mobile guard updated

---

## [Sprint 12 — feat/data-pipeline] · Data Pipeline — Closed

**2026-06-10 → 2026-06-16 · branch: `feat/data-pipeline` · merged to `preview` via PR #21**

### Delivered

- AWS SAM infrastructure: dedicated S3 stack, EventBridge rules, IAM roles (`pipeline/infra/`)
- `places-enricher` Lambda — migrated from a static 11-facility list to a full DB fetch across all 404 facilities, with concurrent Google Places API calls via `ThreadPoolExecutor`
- `places-processor` Lambda — fixed a Supabase upsert SQL error (not-null constraint on `name`), added Unicode normalization for `weekday_hours` (U+202F, U+2009, U+2013) at source
- `dbt-runner` Lambda — in-process `dbtRunner`, multiprocessing patch, `facilities_clean` dbt model with 13 automated data quality tests (13/13 passing)
- `medi_db_health_check` Supabase RPC — dead tuples, long-running queries, deadlocks, called automatically after each dbt test run
- Migrations 004–008: facility place-info columns (phone, business_status, open_now, weekday_hours), `wait_times` table schema, `google_place_id` + `last_enriched_at` columns, and the health-check RPC (plus an `ORDER BY` alias bugfix)
- Full pipeline verified end-to-end in production as of 2026-06-16: enricher → S3 → processor → EventBridge → dbt runner

### Deferred

- ER wait-time ingestion (ERstat + howlongwilliwait.com) — Lambda scaffolding exists (`pipeline/functions/er-wait-scraper`, `er-wait-processor`) but the team decided to move this specific piece to a Railway background worker (cron + scraper + Supabase + Upstash cache update) instead of AWS Lambda, to avoid near-real-time cost overhead. The `wait_times` table schema (migration 005) already exists ahead of this.
- Redis/Upstash cache integration — deferred alongside the ER wait-time worker

---

## [Sprint 11 — feat/push-notifications] · Push Notifications — Closed

**2026-06-07 → 2026-06-19 · branch: `feat/push-notifications` · merged to `preview` via PR #20 (initial), #22, #23 (completion)**

### Delivered — initial build (2026-06-07–12)

- PWA install gate — `PWAInstallModal` with iOS manual-steps, Android native-prompt, and desktop soft-gate variants
- OneSignal Web SDK v16 integration, `usePWAInstall` / `useNotificationPermission` hooks, platform-scoped player ID capture to localStorage
- `/notifications/send` backend endpoint proxying to the OneSignal REST API
- `/test-notif` manual trigger page

### Delivered — completion pass (2026-06-18–19, see `docs/superpowers/plans/2026-06-18-pwa-push-notifications-completion.md`)

- Fixed iOS Safari install never being proposed at all for non-Safari iOS browsers — added an "Open in Safari" guidance variant instead of silently showing nothing
- Unified two diverging platform-detection implementations (`detectPlatform` vs `detectPlatformLabel`) that could mislabel Chrome-on-iOS as `ios_safari`
- Fixed the install-modal dismiss flag being permanent with no expiry — now re-arms after 1 hour
- Fixed a real iOS bug found during live device testing: the code conflated "OS version too old" with "push APIs not yet exposed because the PWA isn't installed yet" (Apple only exposes `Notification`/`PushManager`/`serviceWorker` to installed iOS PWAs) — split into separate `isIosVersionSupported` and `isPushSupported` flags
- Fixed favicon MIME type and added a proper 512×512 manifest icon
- Added a "Test notifications" entry to the mobile drawer menu
- Discovered `npx tsc --noEmit` is a false-negative in this repo — `webapp/tsconfig.json` has `"files": []` with only `"references"`, so it checks an empty file set; must use `tsc -b` or `npm run build`

### Confirmed working end-to-end

Android Chrome, iOS Safari ≥16.4 (live-tested on a real iPhone 15 Pro, iOS 26.4 — install → permission grant → notification delivery all succeeded), desktop Chrome, and correct fallback guidance on unsupported browsers. OneSignal dashboard shows active registered users across platforms.

### Deferred

- A follow-on onboarding-flow feature (GPS preference + push opt-in as a 3rd step in `GettingStartedModal`, persisted to the `profile` table) was scoped but paused mid-design — picking up later, not yet a committed sprint

---

## [Sprint 10 — feat/sandbox-v2] · Sandbox v2 — Static Control Room Page — Closed

**2026-06-07 → 2026-06-11 · branch: `feat/sandbox-v2` · merged to `preview` via PR #19**

### Delivered

- `/sandbox` route — static three-panel desktop-only layout (`SimulationPanel`, `SandboxMap`, `InspectorPanel`), guarded below 1024px viewport width (`SandboxMobileGuard`)
- `SandboxHeader` — flask icon, "MediCoordAI · SANDBOX" badge, environment switcher (back to Production)
- `SandboxMap` — dark CartoDB DarkMatter tiles, category filter dropdown, facility markers from `useFacilities()` with hardcoded mock-facility/active-node fallback when live data is unavailable
- `SandboxSplashScreen` — terminal-style boot animation (6 steps, progress bar, skip-after-1s link, fade-out transition) shown on every `/sandbox` visit
- Nav links wired in both `WebNavBar` and the `Home` page footer
- `InspectorPanel` — chat tab (free-text input, keyword-based mock responses) and logs tab (hardcoded entries)
- Architecture matches the original plan: `SandboxPage` is the sole hook owner; all child components are presentational

### Deferred / not wired

- `SimulationPanel`'s System Shock toggles and playback (play/pause/stop, speed) controls are styled but not connected to any simulation engine (`TODO: wire simulation engine` in code)
- Chat tab is still a mock (keyword-matched canned responses), not a real backend integration
- No automated tests — verified via `tsc -b` only, per the original plan's explicit scope

---

## [Sprint 9] · AI Engineering Depth — Planned

**Not started. Depends on Sprint 8 shipping to production.**

### Planned — LLM engineering improvements on a working system

- **Prompt evaluation**: DeepEval integration, eval dataset from real triage sessions
- **Prompt caching**: Anthropic prompt caching on system prompt (reduces latency + cost)
- **Multi-shot prompting**: few-shot examples in system prompt for edge case handling
- **Temperature tuning**: A/B test temperature 0.1 vs 0.3 on classification accuracy
- **Stop sequences**: constrain structured output to prevent over-generation
- **Embedding with VoyageAI**: symptom similarity search for related past cases
- **Embedding caching**: cache computed embeddings to avoid redundant API calls
- **MCP client integration**: expose triage tools as MCP server for external agent access
- **Custom LLM tools/skills**: formalize `classify_severity` and `get_nearest_facility`
  as typed tool definitions reusable across providers
- **Workflow optimisation**: profile parallel vs sequential execution, reduce p95 latency
- **Agent behavior guidelines**: refine system prompt with explicit behavioral constraints,
  refusal patterns for out-of-scope medical advice, escalation triggers

---

## [Sprint 8 — feat/triage-mvp] · Triage MVP — Working Product to Production — Closed

**Closed — 2026-07-14, with a stated gap.** Task 009 (LLM + routing) shipped and has
since evolved well past this sprint's scope — it's the live system CS1
(`two-pass-tool-orchestration-symptom-triage`) and CS2
(`haversine-proximity-severity-gated-eligibility`) document with real production
metrics. Task 010's next-action buttons did not ship as specified: `useNextActions.ts`
exists but all four handlers (`call911`, `messageEmergencyContact`, `getDirections`,
`saveRecommendation`) are no-op stubs with `TODO (separate task)` comments — no
`tel:911`, `sms:`, or Google Maps deep link is implemented anywhere in the codebase.
Closing the sprint on the strength of Task 009 rather than leaving it open
indefinitely; the stub buttons remain a known, stated gap, not silently dropped.

**Started — 2026-05-20 · branch: `feat/triage-mvp`**

### Priority rationale

Production app still shows the hackathon simulator. A working triage feature
deployed to production takes precedence over AI engineering depth.
Advanced LLM patterns (prompt evaluation, caching, embeddings, MCP) are
deferred to Sprint 9 and will improve a working system, not a stub.

### Definition of done

A logged-in user can describe symptoms in the chat panel, receive a severity
classification and facility recommendation, see a route on the map, and get
contextual next-action buttons — all deployed and working on `main`.

### Task 009 — LLM + Routing (backend, condensed)

Single endpoint handles the full triage loop in one request.

**LLM call (Groq primary, Anthropic fallback):**

- Provider selected via `LLM_PROVIDER` env var — implement both clients behind shared interface
- System prompt: triage assistant persona with explicit severity classification instruction
- Structured output: LLM returns JSON `{ severity, reasoning, response }` via tool call or forced JSON mode
- Conversation context: last 10 messages from session passed as context window
- Temperature: 0.2 (low — triage must be consistent and deterministic)
- Graceful fallback: LLM failure returns safe user-facing error, never raw exception

**Parallel tool execution (asyncio.gather):**

- Tool 1a: LLM call → severity + conversational response (above)
- Tool 1b: lat/lng already in request payload (browser sent with message)
- Both fire simultaneously — Tool 2 waits on both results

**Chained tool execution:**

- Tool 2: Geoapify RouteMatrix → facilities filtered by `accepted_severity`,
  nearest selected, travel time + distance returned
- New service: `backend/services/routing.py`

**Extended request/response:**

```
Request:  { session_id, content, lat?, lng? }
Response: { user_message, assistant_message, triage? }
triage:   { severity, facility, travelMinutes, distanceKm }
          — present only when lat/lng provided and routing succeeded
```

**Sentry trace** on LLM call duration for latency monitoring.

### Task 010 — Map + Chat UI (frontend, condensed)

**Chat panel:**

- Tool-call progress trace while processing:
  "Analyzing symptoms…" → "Locating facilities…" → "Route calculated"
- Assistant message rendered with facility name, category, ETA when triage present
- Next-action buttons card below final assistant message:
  - `emergent`: "Call 911" (tel:911 link) + "Message emergency contact" (SMS composer)
  - `urgent`: "Message emergency contact" + "Get directions" (Google Maps deep link)
  - `moderate` / `routine`: "Get directions" + "Save this recommendation"
  - All user-initiated — no autonomous actions, legal note in code comments

**Map panel:**

- User location pin (blue dot + pulse) placed on triage response
- Dashed polyline from user pin to selected facility
- Selected facility marker enlarged and highlighted
- Route info pill: `{facilityName} · {travelMinutes} min`
- Map resets on "New conversation" click

### Production promotion (end of this sprint)

- Doppler prod config created from staging config
- Render production service created (separate from staging)
- Vercel production domain configured
- `preview` → `main` PR opened and merged

---

## [Sprint 7 — feat/profile-chat] · Profile Onboarding + Chat Foundation — Closed

**Closed — 2026-07-14.** All listed deliverables confirmed shipped: `useProfile`,
`useConversations` hooks, migrations 001–003 (repo now at 009), RLS policies.
`GettingStartedModal` no longer exists under that name — superseded by Sprint 16's
consolidated onboarding wizard (`LocationStep`, `EmergencyContactStep`,
`MedicalProfileStep`, `PushStep`), not a regression.

**Started — 2026-05-17 · branch: `feat/profile-chat`**

### Scope

**Task 007 — Profile + Onboarding (frontend + migrations)**

- `migrations/` folder at repo root: `001_profile.sql`, `002_sessions.sql`, `003_messages.sql`
- Profile table: `user_id`, `getting_started_done`, `location_preference`, `emergency_contact_name`, `emergency_contact_phone`
- Supabase trigger: auto-create profile row on `auth.users` insert (`security definer`)
- Backfill SQL for existing users
- RLS: profile readable/updatable by owner only; sessions and messages service-role only
- `useProfile` hook — reads profile from Supabase directly (client-side RLS)
- `GettingStartedModal` — blocking onboarding modal on first login, location preference + emergency contact
- Chat panel shell: "New conversation" button, past conversations dropdown (stubbed), disabled state when unauthenticated

**Task 008 — Chat Backend + Frontend Integration**

- Backend: `cache_chat.py` — per-user in-memory cache (writer-updates-cache pattern)
- Backend: `services/chat.py` — session creation, message write, past conversations fetch, cursor pagination
- Backend: `routers/chat.py` — all chat endpoints with auth middleware and request ID logging
  - `GET /chat/sessions` — ETag-based, returns 5 sessions × 20 messages
  - `POST /chat/sessions` — creates session, title = first 50 chars of message
  - `POST /chat/message` — writes user + assistant messages (stub: first 50 chars)
  - `GET /chat/sessions/:id/messages?before_id=` — cursor pagination for older messages
- Frontend: `useConversations` hook — silent prefetch on login, ETag, send, create, load older
- Frontend: chat panel fully wired — optimistic updates, real past conversations, session creation on first send
- LLM deferred — assistant response is a stub (first 50 chars of user message + `...`)

---

## [Sprint 6] · Deployment Automation — Closed

**Completed — merged to `preview`.**

### Scope (revised from original plan)

- ~~Vercel preview alias~~ — already using Vercel branch-specific URLs added to Doppler `ALLOWED_ORIGINS`; stable alias not needed at this stage
- ~~Doppler CLI in CI~~ — `ALLOWED_ORIGINS` is managed manually in Doppler; no programmatic update needed right now
- ~~Keep-alive in GitHub Actions~~ — cron-job.org retained; works reliably, no migration value
- ~~IaC / Doppler Terraform~~ — deferred; no fit at current project stage

### What is actually being built

- GitHub Actions workflow: trigger Render deploy webhook on push to `preview`
  **only when files under `backend/` changed** (path filter via `dorny/paths-filter`)
- Vercel already handles frontend deploy automatically — no workflow needed
- `RENDER_DEPLOY_HOOK_MEDICOORD` stored as GitHub Actions repository secret
- Workflow file: `.github/workflows/deploy.yml` (update existing)

---

## [Sprint 5] · Observability + Alerting — Closed

**Completed — merged to `preview`. Telemetry partially verified; may revisit.**

### Delivered

- `prometheus-fastapi-instrumentator` instrumenting all FastAPI routes
- `python-json-logger` — structured JSON stdout, forwarded to Grafana Loki via Render Log Streams
- Sentry Python SDK — `SENTRY_DSN_BACKEND`, FastAPI + Starlette integrations, `capture_message` on startup
- `RequestIDMiddleware` — UUID per request injected into `request.state`, returned as `X-Request-ID` response header
- Protected `/metrics` endpoint via `METRICS_BEARER_TOKEN` bearer check
- Prometheus metrics push loop — daemon thread, 30s interval to Grafana remote write
- Sentry React SDK — `browserTracingIntegration`, `replayIntegration`, `ErrorBoundary`, `maskAllText: true`
- `X-Request-ID` correlation header forwarded from `apiClient.ts` to backend
- All observability env vars documented in `.env.example` and stored in Doppler

### Known issues / deferred

- Grafana metrics push: `'Response' object is not callable` — push handler bug, fix pending
- Sentry frontend: sessions received (200 OK confirmed) but zero performance transactions —
  `tracesSampleRate` and `withProfiler` fix applied on `test/telemetry`, not yet merged
- Grafana dashboard shows "No data" until metrics push bug is resolved
- `test/telemetry` branch retained for ongoing telemetry diagnostics, not merged

---

## [v2.0-preview] — 2026-05 · Active development on `preview` branch

### Completed — Sprint 1: Home UI Refactor

- Replaced three-tab hackathon simulation with a static SPA home page
- 70/30 split layout: Leaflet map (left) + chat panel (right)
- Minimal header: MediCoord AI logo, left-aligned nav, Sign in / Get started buttons
- Leaflet map centered on CN Tower (lat 43.6426, lng -79.3871), zoom 13, OpenStreetMap tiles
- CN Tower rendered as a distinct blue landmark marker with pulse ring
- Health facility markers using Option B cross SVG icon (red, 28px, crisp at all densities)
- Static chat panel: avatar, "How are you feeling?" empty state, three suggestion chips, sticky input
- Removed: simulator engine, wave logic, tab navigation, all three hackathon tab components
- Removed: dead npm packages (`recharts`, `@turf/turf`, `@turf/helpers`, `react-slick`, `@material-tailwind/react`, `@heroicons/react`)
- Auth modal z-index fixed above map overlays (position: fixed, z-40)
- UserMenu refactored to avatar initial circle + dropdown (email + sign out)

### Completed — Sprint 2: Backend v1.0

- FastAPI backend scaffolded with CORS, lifespan startup, and structured routing
- Pydantic models: `Severity`, `FacilityCategory`, `Facility` mirroring Supabase schema
- `GET /` — server info endpoint
- `GET /health` — liveness check with `llmProvider` from env var
- `GET /facilities` — full facility list with optional `?category` and `?severity` filters
- In-memory cache (`cache.py`) loaded at startup via FastAPI lifespan — Supabase queried once per process
- ETag support on `/facilities`: SHA-256 of filtered response, RFC 7232 strong ETag format
- 304 Not Modified returned on matching `If-None-Match` header
- Relative imports throughout (`from .services.x`) for Render deployment compatibility
- Start command: `python -m uvicorn main:app --host 0.0.0.0 --port 8000`
- Supabase facilities table seeded with 393 Toronto-region ODHF v1.1 records
- Three facility categories mapped: `hospital`, `ambulatory`, `residential`
- `accepted_severity` array populated per category for triage routing
- Data source: Statistics Canada Open Database of Healthcare Facilities (ODHF) v1.1

### Completed — Sprint 3: Auth Integration (Supabase)

- Supabase Auth wired on both frontend and backend
- Frontend: `AuthContext.tsx` with `onAuthStateChange` listener for persistent session
- Frontend: `authService.ts` with email/password and Google OAuth via `supabase-js`
- Frontend: `LoginModal.tsx` — centered modal with Sign in / Sign up tabs
- Frontend: `UserMenu.tsx` — avatar circle + dropdown with email and sign out
- Frontend: `apiClient.ts` — fetch wrapper attaching Bearer token to every request
- Frontend: `supabaseClient.ts` — browser Supabase client (anon key, VITE\_ prefix)
- Backend: `AuthMiddleware` — extracts `user_id` from Bearer token into `request.state`
- Backend: `get_current_user` dependency — hard auth gate for protected routes
- Backend: `services/auth.py` — `verify_token()` using Supabase `auth.get_user()`
- Backend: `GET /me` — protected smoke-test endpoint returning authenticated user info
- Doppler: `VITE_SUPABASE_URL` and `VITE_SUPABASE_ANON_KEY` added as frontend vars
  (intentional duplicates of backend vars — Vite requires `VITE_` prefix)

### Completed — Sprint 4: Facilities Prefetch + Map Integration

- `useFacilities` hook — fires on `App.tsx` mount, not inside map component
- ETag stored in `useRef` — subsequent fetches send `If-None-Match`, receive 304 on cache hit
- Map renders real facility markers from API response — `baseData.ts` removed
- Loading spinner shown top-left of map panel until fetch resolves
- Facility count pill updated to `{facilities.length} FACILITIES ACTIVE` (dynamic)
- Facility marker popup on click: name, category, address, accepted severity badges
- `VITE_API_BASE_URL` read from Doppler env, no hardcoded URLs

### Completed — Infrastructure

- Deployment: Vercel (frontend, auto-deploy on `preview` branch commit)
- Deployment: Render free tier (backend, auto-deploy on `preview` branch)
- Secrets: Doppler managing all env vars for frontend and backend
- Keep-alive: cron-job.org pinging `/health` every 10 minutes (Render free tier spin-down prevention)
- Supabase: RLS enabled on `facilities` table, public read policy, service role write only
- Severity schema unified to `routine | moderate | urgent | emergent` across all layers
- All API keys removed from source — no hardcoded secrets anywhere in codebase
- `shared/types.ts` created as single source of truth for TypeScript + Pydantic mirror

---

## [Deferred — v2.1+] · Core Product Features

**These are the next product milestones after Sprint 5 and 6 close.**

### Triage Chat Loop

- Covered in Sprint 8 (MVP) and Sprint 9 (AI engineering depth)

### Auth + Session

- Password reset / forgot password flow
- Email verification enforcement
- Protected frontend routes (React Router guards)
- Persistent session history in Supabase

### Production Promotion (`preview` → `main`)

- Doppler prod config environment created
- Render production service created (separate from staging)
- Vercel production domain configured
- All base infrastructure verified on `preview` before any merge to `main`

---

## [Deferred — v3+]

- KMeans geographic clustering for underserved area identification
- In-house scheduling view rebuilt with real queue data
- Emergency contact alert UI (user-initiated, not autonomous)
- Predictive analytics with real historical data
- MLOps pipeline for model retraining
- Role-based access control

---

## [Hackathon Release] — 2025-05 · Toronto Tech Week 2025

Initial demo build. Submitted as a working proof-of-concept.

### Added

- React/Vite SPA with three-tab navigation: Smart Routing, In-house Scheduling, Predictive Analysis
- Toronto health provider dataset (43 facilities) with coordinates and metadata
- Geoapify Route Matrix API integration for real driving-time routing from patient to provider
- Smart Routing simulation: wave-based random patient generation, nearest-facility assignment, live Leaflet map with severity-colored markers and dashed polylines
- In-house Scheduling view: per-hospital patient queue cards sorted by severity tier then arrival time
- Custom binary min-heap priority queue (`priorityQueue.ts`) for in-house triage ordering
- Predictive Analysis tab: 6-month simulated cohort drift displayed as monthly mini-maps plus aggregate map
- Shared `MapPanel` and `SimulationForm` components used across all three tabs
- GCP Cloud Function (Python) with Gemini 2.5 Flash symptom extraction from free-text (JSON mode)
- Fine-tuned Gemini severity classifier trained on 238 labeled symptom records via Vertex AI
- Simulator control panel: configurable duration, wave interval, and patient count with progress bars
- CN Tower landmark pin as map center reference

### Known Issues at Submission

- Vertex AI fine-tuned endpoint (`8775805933163905024`) never successfully wired — deployed function substitutes `random.choice()` for model inference
- Frontend and backend operate as fully isolated subsystems with no HTTP integration
- Severity schema mismatch across layers
- Geoapify API key hardcoded in client-side source
- No `requirements.txt`, no Docker config, no CI/CD, no environment variable management
- Dead npm packages and unused code throughout
