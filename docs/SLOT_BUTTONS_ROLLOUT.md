# Tap-answer buttons: rollout and measurement

**Status 2026-11-28: the buttons stay off.** A check with the legacy wording on 27 lay vignettes (one provider) showed buttons in 4 conversations, under the minimum of 8. The gate below, which compares against a natural-wording baseline, is outdated and was not run; turning the buttons on needs a new check with new pass rules. The live measurement queries for slot events return nothing while the buttons are off. The switches and migration notes still apply.

Design: `docs/superpowers/specs/2026-11-24-tap-answer-slots-design.md`. The buttons cover the three questions the models really ask: how bad (`pain_band`), how long (`duration`) and when it started (`onset`). A tap is sent as ordinary text, so severity, the red-flag floor and the eval path are unchanged.

## Switches
| Setting | Default | Effect |
|---|---|---|
| `FOLLOWUP_STYLE` | `legacy` | `natural` asks one question per turn |
| `SLOT_BUTTONS_ENABLED` | off | on: the model may call `ask_slot`, a code rule adds buttons when it does not, and `answer` on a message is honoured |

Both stay **off at deploy**. With either off the legacy prompt is byte-identical and `question` is always `null`. Rollback is turning `SLOT_BUTTONS_ENABLED` off: no migration step, the chat path is as before.

Database: migration `0008` only widens two checks on `events` (expand-only). Deploy it together with the backend. It revises `0007`. Rehearsed on the local throwaway database (upgrade, downgrade, upgrade again) on 2026-11-24; the rows with the new values are deleted by the downgrade.

## Gate before the flag may merge
Run the 27 vignettes with the flags on, once per provider, and compare each row with the natural flags-off baseline and the legacy baseline:

```bash
python backend/scripts/symptom_eval/cost_summary.py <flags-on.jsonl> <baseline.jsonl>
```

Pass when, **per provider** (never pooled): mean assistant turns at most baseline + 1, mean tokens at most 1.5 x baseline, emergent under-triage no worse. The exit code is 1 if any provider fails. The nightly gate (7 sentinels) must also pass with the flag on.

How to read it: the eval simulator types its answers, so this gate measures what the extra tool and the prompt block cost, not the effect of tapping. The effect is read live (below). Two known distortions of the turn counts: about 21% of eval replies are the generic line "Could you tell me more about your symptoms?" and 17 replies leak raw tool-call text (mostly the full Ollama run of 2026-11-10). Neither is fixed by this work; read the numbers with that in mind.

## Live measurement (read-only SQL on the demo database)
Closed ids only; message text is never stored in `events`.

```sql
-- tap rate per slot type, last 7 days
select slot_type,
       count(*) filter (where type = 'slot_asked')    as asked,
       count(*) filter (where type = 'answer_tapped') as tapped
from events
where type in ('slot_asked', 'answer_tapped') and created_at >= now() - interval '7 days'
group by slot_type order by slot_type;

-- sessions that reached a recommendation, split by whether buttons were shown and tapped
select saw                             as saw_buttons,
       tap                             as tapped,
       count(*)                        as sessions,
       count(*) filter (where reached) as reached_recommendation
from (
  select session_id,
         bool_or(type = 'slot_asked')            as saw,
         bool_or(type = 'answer_tapped')         as tap,
         bool_or(type = 'recommendation_shown')  as reached
  from events where session_id is not null and created_at >= now() - interval '7 days'
  group by session_id
) s
group by saw, tap;
```
```sql
-- user messages sent before the recommendation, per session (messages are purged after 30 days)
select e.session_id, count(*) as user_turns
from events e
join messages m on m.session_id = e.session_id and m.role = 'user' and m.created_at <= e.created_at
where e.type = 'recommendation_shown' and e.created_at >= now() - interval '7 days'
group by e.session_id;
```

Success (the line in the sand): sessions reaching a recommendation at least equal to the period before the flag, and fewer user turns to a recommendation. Compare against the same query over the 7 days before enabling.

## Provider diagnosis (logs)
- `slot_question` carries `slot_type` and `slot_source` (`model` or `rule`): the share of `rule` per provider shows which providers never call the tool.
- `slot_disagreement` carries `model_slot` and `rule_slot`: the rule's slot was used (the model's slot choice was overridden). A high rate means a provider confuses the slot types; read it per provider.

## Live acceptance run (a paid run: announce the call count first)
About 60 provider calls (Groq, OpenAI, Anthropic: 10 first-turn prompts each, a model pass and a no-tool pass), plus 10 Ollama Cloud calls only if that leg is configured. Run each pass as a detached CLI job that prints one summary line. Pass when every provider gets buttons on at least 8 of 10 matchable questions (by the model or the rule), a hand check of every shown set finds no button that does not fit the question, and disagreements stay within 1 in 20. Record rule recall against model recall: if the rule alone matches the model, drop the tool in a follow-up.

## Known limits
- The rule treats any sentence containing `mild`, `moderate` or `severe` as a how-bad question; a phrasing such as "Was it a severe injury?" would get the pain buttons. This is what the live precision check watches for.
- Buttons are not restored after a page reload (the question is not stored on the message); the typed path is always open.
- A tapped "worst I've ever had" goes through the same red-flag check as typed text; the floor and the mismatch check stay in shadow.
