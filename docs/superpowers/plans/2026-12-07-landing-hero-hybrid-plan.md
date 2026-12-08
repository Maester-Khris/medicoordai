# Landing Hero Option 2 (Hybrid) — Implementation Plan

Date: 2026-12-07 · Branch: `tmp/hero-landing-hybrid` · Spec: `docs/superpowers/specs/2026-12-07-landing-hero-hybrid-design.md`

## Execution Split
- **Task 1 (Asset generation):** Delegate to **`gemini-4-hydrogen-high`** (heavy SVG/Python generator + WebP rasterization work).
- **Tasks 2–5 (React components, handoff wiring, tests, build verification):** Standard frontend implementation in `webapp/`.

---

## Task 1: Build Hybrid Production Assets (WebP base + lightweight motion SVG)
**Owner:** `gemini-4-hydrogen-high`
**Inputs:** `artifacts/landing-hero-v5/work/render_detail_motion.py`, `artifacts/landing-hero-v5/work/render_mobile_motion.py`, `artifacts/landing-hero-v5/work/osm_ext.json` (read-only input), `docs/design/landing-hero/MOTION-SPEC.md`.
**Deliverables:**
- `artifacts/landing-hero-v5/work/build_hybrid_assets.py`
- `webapp/public/hero/toronto-dusk-desktop.webp` (`1440×640`, `<= 120 KB`)
- `webapp/public/hero/toronto-dusk-mobile.webp` (`390×760`, `<= 50 KB`)
- `webapp/public/hero/toronto-dusk-desktop-motion.svg` (`viewBox="0 0 1440 640"`, `<= 45 KB`)
- `webapp/public/hero/toronto-dusk-mobile-motion.svg` (`viewBox="0 0 390 760"`, `<= 25 KB`)

**Steps:**
1. Emit map-only static SVGs (excluding all 8 animated groups and excluding all mockup UI chrome) and rasterize via headless Chrome (`1440×640` desktop, `390×760` mobile) -> convert to WebP (`PIL` / `cwebp`) within size budgets.
2. Emit lightweight motion-only SVGs containing only the 8 animated `<g>` groups + required `<defs>` gradients + `<style>` keyframes + `@media (prefers-reduced-motion: reduce)` rule. If window groups exceed the byte budget, keep base windows in the WebP and emit a curated subset of pulsing window accents in the SVG overlay.
3. Verify file sizes, transparent background on motion SVGs, alignment against approved PNGs, and presence of `prefers-reduced-motion: reduce` in both SVGs.

---

## Task 2: Build Hybrid Hero Components (TDD)
**Files:**
- `webapp/src/components/landing/hybridHero/HybridHero.tsx` (main responsive full-bleed hero container + map/motion/route layers)
- `webapp/src/components/landing/hybridHero/HeroChatOverlay.tsx` (desktop v4 glass chat sheet + mobile v6 peek sheet + submit handler)
- `webapp/src/components/landing/hybridHero/HeroDock.tsx` (4-pill dock: Chat, Find by address inline lookup, Open map, disabled `"Navigate - soon"`)
- `webapp/src/components/landing/hybridHero/HeroMapPins.tsx` (sample glowing route SVG + clickable facility chips for Queen St W Walk-in Clinic, St. Michael's Hospital, Union Station)
- `webapp/src/components/landing/hybridHero/HybridHero.test.tsx` (Vitest unit/render tests)

**Test-first assertions (`HybridHero.test.tsx`):**
1. Renders `<h1>` headline `"Describe symptoms."` / `"Route to Toronto care."`.
2. Renders desktop glass chat sheet & mobile peek sheet with `moderate` badge and no disallowed severity labels.
3. Renders 4 dock pills with `"Navigate - soon"` disabled (`disabled` / `aria-disabled="true"`).
4. Renders required footer (`"Guest demo. Not medical advice. In an emergency call 911."`) and `"© OpenStreetMap contributors"` attribution link.
5. Submitting chat input navigates to `/app` with `{ state: { initialPrompt } }`.
6. Clicking `Open map` or facility chip navigates to `/app`.
7. Clicking `Find by address` reveals the address lookup input (when `lookup_enabled` is true) and submits through `useGeocode` -> `lookupUrl`.
8. SSR-safe: renders cleanly without `window.matchMedia` errors.

---

## Task 3: Wire `/app` Initial Prompt Handoff
**Files:**
- `webapp/src/Menucomponents/Home.tsx`
- `webapp/src/components/mobile/MobileLayout.tsx`
- Add/update unit tests covering `location.state.initialPrompt` prefill.

**Behavior:**
- Read `initialPrompt` from `location.state` (trimmed, non-empty string).
- Desktop (`Home.tsx`): initialize `chatPrefill` with `{ text: initialPrompt, id: 1 }` and ensure `chatOpen` is `true`.
- Mobile (`MobileLayout.tsx`): initialize `omniValue` with `initialPrompt` and open sheet to chat-ready state (`'half'` or `'peek'` with focused input).
- Clear/ignore empty strings; never auto-send an LLM request without explicit confirmation or follow existing `chatPrefill` semantics.

---

## Task 4: Integrate `HybridHero` into `LandingPage.tsx`
**Files:**
- `webapp/src/pages/LandingPage.tsx`
- `webapp/src/components/landing/heroMap3d/frame.test.ts` (update or scope so it doesn't fail when `LandingPage.tsx` switches from `<HeroMap3D>` to `<HybridHero>`)

**Steps:**
1. Replace the current split-column `<main>` hero block (lines 300–516 of `LandingPage.tsx`) with `<HybridHero />`.
2. Remove dead omni-input demo state/handlers (`SHOW_OMNI_INPUT` block) from `LandingPage.tsx` if unused, keeping header, "Why MediCoord AI", "How it works", FAQ, JSON-LD scripts, cookie banner, and page footer intact.
3. Keep `LookupBox.tsx` intact (reused or referenced by `HeroDock` inline address lookup).

---

## Task 5: Full Verification (Tests, Build, Prerender, Visual Check)
**Commands (run from `webapp/`):**
1. `npm test` — all Vitest suites pass (including `HybridHero.test.tsx`, `LookupBox.test.tsx`, `frame.test.ts`).
2. `npm run lint` — zero ESLint errors.
3. `npm run build` — `tsc -b && vite build && node scripts/prerender.mjs` succeeds cleanly (`/` prerenders with `<h1>`).
4. Visual check via Vite preview + headless Chrome at `1440×900` (desktop) and `390×844` (mobile), plus `prefers-reduced-motion: reduce` emulation check, comparing against `docs/design/landing-hero/renders/`.
5. Do NOT commit or push until owner reviews and gives the word.
