# Map-first layout for lookup arrivals (S3b)

Date: 2026-11-22 · Size: small change (one task) · Status: draft for review · Depends on: address lookup (S3, commits 1-5 on `tmp/agy-lookup`)

## Intent and why
A visitor who types an address on the landing page wants to see where care is. Today the desktop `/app` opens as the assistant: a chat panel with starter prompts takes a third of the screen and the map is secondary. That is the wrong first impression for a lookup. On mobile the app is already map-first (bottom sheet in `peek`, input bar, Map / Facilities / Chat tabs); desktop should match.

This is also the first piece of the screen the agentic navigation sprint needs: a full-screen map with the conversation collapsed behind one entry point. Decided by the user on 2026-11-22 after comparing two throwaway builds (screenshots in `.playwright-mcp/s3b-*.png`): one shell, two skins of its entry point. Build the quiet one now, plan the terminal one later.

## Goals
- A lookup arrival on desktop opens with the map full width and the conversation collapsed to a slim rail (56 px) with a chat button.
- Opening the rail returns today's two panes (chat 1 : map 3). Nothing the visitor typed or the map's pan and zoom is lost on open.
- One shell with one named slot for the collapsed entry point, so the agentic screen adds a variant instead of a second screen.

## Non-goals
- The terminal bar (full-width input at the bottom, `>:` prompt, transcript overlay). It belongs to the agentic navigation sprint; this spec only keeps the slot open for it.
- Changing the layout of any `/app` visit that is not a lookup arrival, or anything on mobile.
- Re-collapsing the conversation once opened, remembering the choice, or animation beyond a short width transition.
- Moving the map overlays (legend, recentre button). The rail does not touch them.

## Anti-goals (a failure even if it works)
- A second `Home` screen, or any copy of the chat or map logic.
- The collapsed state unmounting the map or the chat (map resets, conversation lost).
- A rail a first-time visitor cannot find or operate from the keyboard.

## Constraints
- TypeScript strict, no `any`, props interfaces; no new npm package.
- Existing look (glass panels, mint `#48F6C1`, `#7AA0B0` muted text); no new visual direction.
- No flag of its own: the arrival is only produced by the lookup box, which is behind `LOOKUP_ENABLED`. A hand-typed `/app?lat&lng` URL gets the same layout; that is acceptable.
- Pure logic is unit-tested (no React testing library in the repo; jsdom with `act` is available, as in `EmergencyCall.test.tsx`).

## Approaches considered
1. **Bottom bar over the map (A).** Obvious place to type and the picture of the agentic screen, but it overlaps the legend and recentre button at desktop widths (seen in the build: "Your locatio…" clipped) and needs the map overlays moved. Rejected for now: that cost belongs with the terminal variant.
2. **Slim rail (B).** Clean, no overlay conflicts, lowest risk for a simple lookup. Its weakness, a quiet cue, is acceptable when chat is optional. **Chosen**, with the terminal bar as the planned second variant of the same slot.
3. **Two separate screens.** Rejected: duplicates the shell and the state, which must stay in one place.

## Design
- `Home.tsx` keeps one row with the chat wrapper and the map wrapper, both always mounted. A single state `chatOpen` decides the chat wrapper: hidden (`display: none`) when collapsed, `flex-[1]` when open. The rail is a sibling shown only while collapsed.
- The initial state comes from one pure function, `initialChatOpen(lookupAnchor: LookupAnchor | null): boolean` (false for a lookup arrival, true otherwise), unit-tested. Home reads the anchor once with the existing `readLookupAnchor`, as `MapPanel` and `App` do. No query parameter (the spike used `?chat=` only to compare variants).
- The collapsed entry point is a component with a narrow contract, `CollapsedChatEntry` taking `onOpen: () => void`; today it renders the rail. The agentic variant adds a second component behind the same contract and a layout option; Home does not change.
- Opening moves keyboard focus to the chat input. The rail button has `aria-label="Open conversation"` and a visible focus ring; the "Chat" label is vertical text under it, as in the build.
- Reference: the throwaway build is on branch `tmp/agy-s3b-spike` (`CollapsedChat.tsx`, `Home.tsx` changes). Reuse the rail markup; do not merge the branch (it carries the `?chat=` switch and the bar variant).

## Known cost for the agentic sprint (not this task)
A full-width terminal bar sits on the map's bottom edge. The legend and recentre button need a bottom inset (a prop on `MapPanel`) when that variant is on.

## Verification
- Unit: `initialChatOpen` for a lookup anchor and for none.
- Browser (Playwright, desktop 1440 x 900): lookup arrival shows the rail and a full-width map; click opens two panes and the chat input has focus; a normal `/app` visit shows two panes; mobile (390 x 844) unchanged.
- `tsc -b`, full vitest, lint no new errors.

## Left to the builder
Transition timing and exact rail styling, within the existing glass look.

## Lenses
clean-architecture: Home composes, the entry point is a replaceable detail behind one contract. pragmatic-programmer: one shell (DRY, orthogonal) and no terminal bar until needed (YAGNI); the spike was a prototype and stays throwaway. clean-code: one pure function holds the only decision. frontend-design: reuse the existing look, spend effort on the cue and the keyboard path.
