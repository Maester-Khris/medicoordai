# Map plan payload: send candidates, not the whole index (short design)

Date: 2026-12-03 · Size: small change (one function and its tests) · Owner: approved approach B and the typed-name rules in conversation on 2026-12-03.

## Intent
`POST /map/plan` sends the model every facility (308 entries: id, name, category, address) on every request. On the production provider (Groq on-demand, 8,000 tokens per minute) the request is about 15,000 tokens and is refused with HTTP 413, so every non-health plan returns `unavailable`. The map UI check on 2026-12-03 found this. Even with a bigger quota it would waste tokens and add latency on every query.

## Why the model does not need the index
Only two actions take a facility id: `focus_facility` and `emphasize`. Every other action is an enum, a bounded integer or an opaque handle (`first_result`, `all_results`, `anchor`). `search_facilities` runs in code. So "hospitals within 3 km" needs zero ids. The map-nav spec already says the model must never invent ids.

## Approaches considered
- A. No ids at all; names only from chips. Smallest, but a typed name without a chip silently does nothing, and the `@facility` chip UI is not built (only `@location` exists). Rejected for Sprint 26.
- B. Code selects at most 8 candidate facilities whose names match the query and sends only those. Typed names work; payload is small. **Chosen.**
- C. Two model calls (plan, then resolve). Doubles latency. Rejected.
- D. Compress the index or pay for a higher tier. Treats the symptom. Rejected by the owner.

## Design
1. `select_candidates(query, facilities, limit=8)` is a pure function in `services/map_plan.py`. It returns index entries (`id`, `name`, `category`, `address`) for facilities whose distinctive name words appear in the query.
   - Normalise: lowercase, strip accents and punctuation, split on whitespace.
   - Generic words never count as evidence: a small constant set such as hospital, clinic, health, centre, center, care, home, community, services, medical, the, of, and, near, nearest, open, within, show, find, km. The builder may extend it.
   - A facility is a candidate when it has at least one distinctive word and at least half of its distinctive words are in the query. Order: more matched words first, then name, then id. Cap at 8.
   - No match returns an empty list (the common case).
2. `plan_map_request` builds `known_ids` from the candidates only. The payload key is `candidates` (was `facilities`); the system prompt and the `emit_map_plan` description say "candidates". A facility id that is not a candidate fails validation as today (outcome `empty`).
3. The payload is `{query, has_user_coords, has_anchor, candidates}`. The system prompt stays first and unchanged between requests so provider prompt caching can apply.
4. The bare `except` keeps the outcome `unavailable` but logs a `reason`: the exception class name and, when present, its integer `status_code`. Never the message (it can carry account details) and never the query.
5. Contract test: the full message list for the 308-facility seed with a query that matches 8 long names stays under 8,000 characters (about 2,000 tokens). A request with no match stays under 4,000.

## Goals, non-goals, anti-goals
- Goals: a plan request fits Groq's 8,000 tokens-per-minute limit with room for several requests per minute; typed facility names still work; ids can only come from the candidate list.
- Non-goals: the `@facility` chip and picker UI, a `mentions` request field, a code-written "which one?" or "not found" answer (frontend work, later), changing `parse_plan`, the red-flag path, rate limits or the 6-second timeout.
- Anti-goal: a change that passes by making facility names unreachable (empty candidates always) or by letting the model emit ids it was not given.

## Limits
- Name matching is a word overlap, not fuzzy matching: a misspelled name finds nothing and the plan simply has no facility action.
- With candidates sent, a named-facility query still depends on the model picking the right candidate; the validator only guarantees it is one of the candidates.
- The 6-second timeout was a starting guess; re-measure latency once the payload is small (verification step).

## What is left to the builder
The exact generic-word set, tie-breaking details, accent stripping method (standard library), and test layout.

## Skills that shaped decisions
- clean-architecture: the selector is a pure function in the core; the router and provider stay outside.
- pragmatic-programmer: a contract test on payload size (design by contract), reversible behind the existing `MAP_NAV_MODE` flag, one authority for what the model may reference.
- clean-code: one small function per rule, named constants, tests named by behaviour, the error path logs a reason instead of swallowing it.
