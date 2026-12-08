# Landing Hero Option 2 (Hybrid) — Design Spec

Date: 2026-12-07 · Branch: `tmp/hero-landing-hybrid` · Base decisions: `docs/design/landing-hero/DECISIONS.md`, `docs/design/landing-hero/MOTION-SPEC.md`

## 1. Goal
Replace the current split-column `HeroMap3D` section on `/` (`webapp/src/pages/LandingPage.tsx`) with the approved full-bleed **Option 2 (Hybrid)** Toronto dusk hero on desktop and mobile, preserving all below-the-fold sections ("Why MediCoord AI", "How it works", FAQ, cookie banner, footer) and SSR prerendering (`webapp/scripts/prerender.mjs`).

## 2. Visual & Layer Architecture
Four stacked layers inside a responsive full-bleed hero frame (`#061219` backdrop, `aspect-[1440/640]` min-height `560px` max-height `720px` on desktop `>= 1024px`; `min-h-[calc(100svh-4rem)]` on mobile `< 1024px`):

1. **Layer 1 — Static Map Base (`<picture>` / `<img>` WebP)**
   - Desktop: `webapp/public/hero/toronto-dusk-desktop.webp` (`1440×640`, target `<= 120 KB`).
   - Mobile: `webapp/public/hero/toronto-dusk-mobile.webp` (`390×760`, target `<= 50 KB`).
   - Rendered from map-only static groups in `artifacts/landing-hero-v5/work/render_detail_motion.py` and `render_mobile_motion.py` (no baked UI chrome, headline, chat sheet, chips, dock, or footer).
   - `fetchPriority="high"`, `decoding="async"`, `object-cover` matching the SVG overlay `preserveAspectRatio="xMidYMid slice"`.

2. **Layer 2 — Lightweight CSS-Animated SVG Overlay (`aria-hidden="true"`, `pointer-events-none`)**
   - Desktop: `webapp/public/hero/toronto-dusk-desktop-motion.svg` (`viewBox="0 0 1440 640"`, target `<= 45 KB`).
   - Mobile: `webapp/public/hero/toronto-dusk-mobile-motion.svg` (`viewBox="0 0 390 760"`, target `<= 25 KB`).
   - Contains only the 8 animated groups from `MOTION-SPEC.md`: `#map-water-waves`, `#map-water-reflections`, `#map-windows-warm-a`, `#map-windows-warm-b`, `#map-windows-cool-a`, `#map-windows-cool-b`, `#map-beacons`, `#map-haze`, plus their required `<defs>` gradients and `<style>` keyframes.
   - Includes `@media (prefers-reduced-motion: reduce)` rule disabling all animations (`animation: none !important; transform: none !important; opacity: 1 !important;`).
   - GPU-only properties (`opacity`, `transform: translateX`). Inlined or rendered via `<img>`/`<object>` — prefer `<img>` or lightweight inline component only if CSS media query works consistently across browsers (`<img>` with embedded `<style>` respects `prefers-reduced-motion` in Chromium/Firefox/Safari; verify in headless Chrome).

3. **Layer 3 — Sample Route & Facility Pin Overlay (SVG/HTML, percentage-anchored to map frame)**
   - Glowing mint-to-cyan sample route polyline from Union Station (`you are here · Union Station`) to `Queen St W Walk-in Clinic` (`0.7 km · ~20 min wait`), plus secondary pin for `St. Michael's Hospital` (`1.0 km · ~35 min wait`).
   - Real HTML/CSS floating glass chips positioned responsively to match the approved renders (`docs/design/landing-hero/renders/landing-hero-map-motion.png` and `landing-hero-mobile-motion.png`). Clicking a facility chip navigates to `/app`.

4. **Layer 4 — Real Interactive HTML/CSS UI Overlays**
   - **Top-left Headline Block:**
     - `<h1>` (required by `prerender.mjs`): `Describe symptoms.` (white) + `Route to Toronto care.` (`#48F6C1` mint).
     - Subtitle: `Toronto health coordination demo — describe what you feel in chat to see nearby care on the map.`
   - **Desktop (`>= 1024px`) — v4 Floating Glass Chat Sheet (left column):**
     - Header: mint status dot + `Symptom Chat` + severity badge `moderate` (blue outline pill; only `routine | moderate | urgent | emergent` allowed).
     - Sample conversation preview:
       - User bubble: `"Twisted my ankle near Union Station. Swelling fast, hard to put weight on it."`
       - Assistant bubble (`MediCoord AI`): `"Walk-in assessment or ER can check this:"` with bullet items `Queen St W Walk-in · 0.7 km · ~20 min` and `St. Michael's Hospital · 1.0 km · ~35 min`, plus link `"I marked 2 options near you →"` (navigates to `/app`).
     - Real `<form>` input: placeholder `"Describe symptoms to start chat..."` + mint submit arrow button.
   - **Mobile (`< 1024px`) — v6 Peek Chat Sheet (bottom, above dock, leaving ~50% map visible):**
     - Grab handle pill + 1-line summary: mint dot + `Twisted ankle · 2 options marked ↑` + `moderate` badge.
     - Real `<form>` input: `"Describe symptoms to start chat..."` + mint submit arrow button.
   - **Bottom 4-Pill Dock (desktop centered; mobile full-width bar):**
     1. `Chat` (active mint border): focuses the hero chat input (or toggles back from inline address mode).
     2. `Find by address`: reveals inline address lookup form (reusing `useGeocode` + `lookupUrl` from `LookupBox`, gated by `config.lookup_enabled`; falls back to `/app` if disabled).
     3. `Open map`: navigates directly to `/app` (live MapLibre map).
     4. `Navigate - soon`: `disabled` / `aria-disabled="true"`, greyed out, never clickable or shown working.
   - **Footer & Attribution Bar (bottom of hero):**
     - Left: `"Guest demo. Not medical advice. In an emergency call 911."`
     - Right (above peek sheet on mobile, bottom-right on desktop): `"© OpenStreetMap contributors"` linking to `https://www.openstreetmap.org/copyright`.

## 3. Interactive Handoff to MapLibre (`/app`)
- **Submit chat input** (desktop glass sheet or mobile peek sheet): navigates via `navigate('/app', { state: { initialPrompt: trimmed } })`.
  - In `webapp/src/Menucomponents/Home.tsx` and `webapp/src/components/mobile/MobileLayout.tsx`, read `location.state?.initialPrompt` on mount, open chat, and prefill the composer (`chatPrefill` on desktop / `omniValue` on mobile) so the visitor lands directly on the interactive MapLibre map with their prompt ready to send (zero unconfirmed API spend).
- **Submit `Find by address`** (dock pill -> inline `LookupBox` flow): geocodes via `useGeocode()`, then `navigate(lookupUrl(result.lat, result.lng), { state: { label: result.label } })` — exact existing contract (4-decimal coords in URL, place label in router state).
- **Click `Open map`, facility chip, or `"I marked 2 options near you →"`**: `navigate('/app')`.

## 4. Standing Constraints & Non-Goals
- Standing copy rules (`DECISIONS.md`):
  - Severity labels: `routine | moderate | urgent | emergent` only.
  - No stats, awards, testimonials, or medical claims.
  - `"Navigate - soon"` always greyed/disabled.
  - Required footer text & `"© OpenStreetMap contributors"` attribution always visible.
- SSR / Prerender safety:
  - No unguarded `window` / `matchMedia` calls in render body; responsive layout driven by Tailwind CSS breakpoints (`lg:`) + `<picture>` media queries so prerendered HTML matches client hydration cleanly.
  - Preserve `<h1` anchor in `LandingPage.tsx` so `scripts/prerender.mjs` passes.
- Heavy visual/generator work (`build_hybrid_assets.py` producing WebP + lightweight motion SVGs) MUST be delegated to **`gemini-4-hydrogen-high`**.
- Keep existing `HeroMap3D` files untouched until we confirm whether to retire them in a follow-up cleanup; update `frame.test.ts` only if it fails when `<HeroMap3D` is swapped out of `LandingPage.tsx`.
