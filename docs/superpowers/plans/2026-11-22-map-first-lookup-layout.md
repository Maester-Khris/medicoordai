# Map-first Lookup Layout Implementation Plan (S3b)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** On desktop, a visitor arriving from the landing page address lookup sees the map at full width with the conversation collapsed to a 56 px rail; opening it restores today's two panes.

**Architecture:** `Home.tsx` keeps both panes always mounted and adds one boolean, `chatOpen`, whose initial value comes from one pure function. The collapsed entry point is a small component with a one-callback contract, so the agentic sprint can add a terminal-bar variant behind the same contract without touching `Home`.

**Tech Stack:** React 18, TypeScript strict, Tailwind and inline styles as in `Home.tsx`, vitest (jsdom with `act`, as in `EmergencyCall.test.tsx`), Playwright for the browser check.

**Spec:** `docs/superpowers/specs/2026-11-22-map-first-lookup-layout-design.md`

**Lenses applied:** clean-architecture (Home composes; the entry point is a replaceable detail behind `onOpen`), pragmatic-programmer (one shell, no terminal bar yet; the spike branch is a prototype and is not merged), clean-code (the only decision lives in one named pure function), frontend-design (reuse the existing glass look; effort goes into the cue and the keyboard path).

## Global Constraints
- Branch from `tmp/agy-lookup` (it holds `readLookupAnchor` and `LOOKUP_PROXIMITY`); never on `main` or `preview`; nothing is pushed.
- TypeScript strict, no `any`, a props interface for each component; no new npm package.
- Existing look only: glass panel `rgba(10, 29, 39, 0.82)` with blur 16 px and border `1px solid rgba(28, 70, 89, 0.55)`, mint `#48F6C1` with dark glyph `#061219`, muted text `#7AA0B0`.
- Rail width 56 px; open layout is chat `flex-[1]` and map `flex-[3]`, exactly as today.
- Applies only on desktop (`Home.tsx`) and only to a lookup arrival; mobile and every other `/app` visit are unchanged. No flag and no query parameter.
- Commits: conventional, one logical commit, **needs the user's explicit approval**, no AI attribution; spec and plan are committed together first. Env via `doppler run --project medicoord --config dev_personal` (never the repo-dir default, see memory sprint25-lookup-local-stack).

## Review Focus
- A garbage or missing `lat`/`lng` is not a lookup arrival: the page opens with two panes as today (Task 1, `initialChatOpen(null)`).
- The rail is a real `<button>`: Tab reaches it, Enter and Space open the conversation, and focus lands in the chat input (Task 1 test and browser step).
- Collapsing must not unmount anything: the chat input exists in the DOM (hidden) while collapsed and the map keeps its pan and zoom when the chat opens (browser step).
- Desktop widths from 768 px up: rail 56 px plus map must not overflow or clip the legend (browser step at 800 and 1440).
- Users who prefer reduced motion get no width animation (Task 1 step on the transition).

---

### Task 1: Collapsed chat rail for lookup arrivals

**Files:**
- Create: `webapp/src/lib/chatLayout.ts`, `webapp/src/lib/chatLayout.test.ts`
- Create: `webapp/src/Menucomponents/subcomponent/CollapsedChatEntry.tsx`, `webapp/src/Menucomponents/subcomponent/CollapsedChatEntry.test.tsx`
- Modify: `webapp/src/Menucomponents/Home.tsx` (the body row, lines 96-134)

**Interfaces:**
- Consumes: `LookupAnchor` and `readLookupAnchor(): LookupAnchor | null` from `webapp/src/lib/lookupAnchor.ts`.
- Produces: `initialChatOpen(anchor: LookupAnchor | null): boolean` in `chatLayout.ts` (false for a pin, true for null). `CollapsedChatEntry` with props `interface CollapsedChatEntryProps { onOpen: () => void }`, rendering the rail.

- [ ] **Step 1: Write the failing tests.**
  - `chatLayout.test.ts`: `initialChatOpen({ lat: 43.65, lng: -79.38 })` is `false`; `initialChatOpen(null)` is `true`.
  - `CollapsedChatEntry.test.tsx` (`// @vitest-environment jsdom`, `act`, `createRoot`, copied harness from `EmergencyCall.test.tsx`): renders exactly one `button` with `aria-label="Open conversation"`; clicking it calls `onOpen` once; the text "Chat" is present; the button is a `<button>` that is not disabled and has no negative `tabIndex`.
- [ ] **Step 2: Run to verify they fail.** `cd webapp && npx vitest run src/lib/chatLayout.test.ts src/Menucomponents/subcomponent/CollapsedChatEntry.test.tsx` (expect failures: modules missing).
- [ ] **Step 3: Implement `initialChatOpen` in `lib/chatLayout.ts`** (one line plus a comment saying why a lookup arrival starts map-first).
- [ ] **Step 4: Implement `CollapsedChatEntry`.** A column 56 px wide, `flex: none`, full height of the row, glass style as in `Home.tsx` (`GLASS_PANEL`). Do not import it from `Home.tsx` (that would be a cycle); repeat the five style keys in the component with a comment that they mirror `Home`'s. Top: a 40 px round mint button with a chat-bubble icon, `aria-label="Open conversation"`, visible focus ring (`outline: 2px solid #48F6C1`, `outlineOffset: 2`). Below it the word "Chat" in `#7AA0B0`, 11 px, `writing-mode: vertical-rl`. Reference build to copy the markup from: branch `tmp/agy-s3b-spike`, file `webapp/src/Menucomponents/subcomponent/CollapsedChat.tsx` (`ChatRail`); do not copy its `ChatBar` or anything else.
- [ ] **Step 5: Wire `Home.tsx`.**
  - `const [chatOpen, setChatOpen] = useState(() => initialChatOpen(readLookupAnchor()))`.
  - Keep both wrappers mounted. The chat wrapper gets `display: 'none'` while `!chatOpen`; when open it is today's `flex-[1]` panel. Render `<CollapsedChatEntry onOpen={() => setChatOpen(true)} />` before it only while `!chatOpen`. The map wrapper stays `flex-[3]`.
  - Animate the chat wrapper's flex change only with `transition: flex 200ms ease` inside a `@media (prefers-reduced-motion: no-preference)` rule (a small `<style>` block or Tailwind `motion-safe:` class); no animation otherwise.
  - Focus: a ref on the chat wrapper and an effect that runs when `chatOpen` turns true and focuses the first `textarea, input` inside it. Skip on first render.
  - Do not change `ChatPanel` or `MapPanel`.
- [ ] **Step 6: Run the unit tests and the repo checks.** `cd webapp && npx vitest run && npx tsc -b && npm run lint`; expect all pass and no new lint errors (the 12 existing warnings stay). Run vitest via `doppler run --project medicoord --config dev_personal --` from the main repo directory if a file needs the Supabase variables.
- [ ] **Step 7: Browser check (Playwright against `make ROOT=<worktree> local-up`).**
  - 1440 x 900, `/app?lat=43.6793&lng=-79.3517`: rail visible, map full width, legend fully visible, pin centred, `document.querySelector` finds the chat input (hidden), no console errors except OneSignal.
  - Tab to the rail button, press Enter: two panes return, focus is in the chat input, map zoom and centre unchanged.
  - `/app` with no parameters and `/app?lat=abc&lng=1`: two panes as today.
  - 800 x 900: rail plus map, no horizontal scroll, legend not clipped.
  - 390 x 844 with the lookup URL: unchanged mobile layout.
  - Save screenshots under `.playwright-mcp/` and report anything off.
- [ ] **Step 8: Commit (after the user's approval):** `feat: open desktop lookup arrivals map-first with a collapsed chat rail`. Stage the 5 files in one `git add`. Then `graphify update .`.

## Self-review
- Spec coverage: collapsed rail for lookup arrivals (steps 3-5), open restores two panes and keeps state (step 5, step 7), one shell with a slot (`CollapsedChatEntry` contract), lookup-only scope and unchanged mobile (steps 5, 7), keyboard and focus (steps 1, 5, 7), `initialChatOpen` tested (step 1), terminal bar and overlay inset explicitly out of scope.
- Types consistent: `LookupAnchor`, `readLookupAnchor`, `initialChatOpen`, `CollapsedChatEntry`, `CollapsedChatEntryProps` used identically in every step.
- Proportion: one task, one commit, matches a small-change spec.
