# Landing Hero v5/v6 — Owner Decisions

Date: 2026-12-07

## Decisions (all 4 open items settled)
1. **Mobile (v6) chat sheet:** Shrink to **peek state** (input + 1 line) so the map gets ~50% of screen height (instead of the ~150px band).
2. **Desktop overlay:** **Keep v4 floating glass chat sheet** on desktop (shows live chat + map together; mobile uses peek state). Do not switch to v3 command bar.
3. **Web shoreline/lake fix:** **Yes**, apply the mobile shoreline/lake fix (synthesised Queens Quay shore, water, waves, reflections, Toronto Islands using `osm_ext.json`) to web via `render_detail2.py`, writing a new output SVG.
4. **Motion step:** **Yes**, write motion spec now (`artifacts/landing-hero-v5/MOTION-SPEC.md`); build later with **agy Hydrogen High** (per owner's hero model rule).
5. **Sign-off (2026-12-07):** Owner approved both rendered motion outputs: `artifacts/landing-hero-v5/landing-hero-map-motion.svg` (`.png`) and `artifacts/landing-hero-v6-mobile/landing-hero-mobile-motion.svg` (`.png`).
6. **App landing page integration (2026-12-07):** **Option 2 (Hybrid)** — static WebP base (~120 KB web / ~50 KB mobile) + lightweight CSS-animated SVG overlay (waves, reflections, window pulses, beacons, haze, `prefers-reduced-motion`) + real HTML/CSS overlays (headline, desktop glass chat sheet, mobile peek sheet, pins/chips, dock, footer, OSM attribution). Clicking `Open map`, `Find by address`, or submitting chat transitions to the real interactive MapLibre map.

## Standing rules (unchanged)
- Dock entry points: Chat, Find by address, Open map, `"Navigate - soon"` (greyed, never shown working).
- Severity labels: `routine | moderate | urgent | emergent` only. No stats, awards, testimonials, or medical claims.
- Footer: `"Guest demo. Not medical advice. In an emergency call 911."`
- Attribution: `"© OpenStreetMap contributors"` wherever the map shows publicly.
- Never edit 2-3 MB SVGs in place; update generators in `artifacts/landing-hero-v5/work/` and write new output files.
- Real landing page uses a tile layer (MapLibre), not the SVG. App code stays untouched until asked.
