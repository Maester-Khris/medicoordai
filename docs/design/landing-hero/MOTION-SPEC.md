# Landing Hero v5/v6 — Motion Spec

Date: 2026-12-07 · Target builder: **agy Hydrogen High** (never edit 2-3 MB SVGs in place)

## 1. Design direction
Subtle dusk-city atmosphere on the map layer only. Restraint over busyness: keep overlays, labels, buildings, and roads rock-steady so the hero reads as a live calm map, not scattered AI animation.

Implementation: **one CSS `<style>` block** injected into `<defs>` (or top of `#toronto-map-layer`) by the Python generators (`artifacts/landing-hero-v5/work/render_detail2.py` for web, `render_mobile2.py` for mobile). No SMIL `<animate>` tags (SMIL bloats multi-MB SVGs and does not respect `prefers-reduced-motion`).

## 2. Which hooks move (and how)
Both `render_detail2.py` and `render_mobile2.py` already emit these exact `<g id="...">` groups:

| Group ID | Property | Keyframes / range | Duration & timing | Notes |
|---|---|---|---|---|
| `#map-water-waves` | `transform`, `opacity` | `translateX(-2.5px)` / `0.78` -> `translateX(2.5px)` / `1.0` | `10s ease-in-out infinite alternate` | Slow harbour swell; use `+-1.5px` on mobile |
| `#map-water-reflections` | `opacity` | `0.65` -> `0.95` | `7s ease-in-out 1.5s infinite alternate` | Gentle shoreline shimmer |
| `#map-windows-warm-a` | `opacity` | `0.84` -> `1.0` | `9s ease-in-out 0s infinite alternate` | Staggered city-light breath |
| `#map-windows-warm-b` | `opacity` | `0.82` -> `1.0` | `13s ease-in-out -4s infinite alternate` | Negative delay avoids synchronized start |
| `#map-windows-cool-a` | `opacity` | `0.85` -> `1.0` | `11s ease-in-out -2s infinite alternate` | Subtle cool-office pulse |
| `#map-windows-cool-b` | `opacity` | `0.83` -> `1.0` | `15s ease-in-out -7s infinite alternate` | Longest cycle to break repetition |
| `#map-beacons` | `opacity` | `0.35` -> `1.0` -> `0.35` | `3.6s ease-in-out infinite` | Slow rooftop / tower aviation pulse |
| `#map-haze` | `opacity` | `0.88` -> `1.0` | `14s ease-in-out infinite alternate` | Barely-there dusk atmosphere shift |

## 3. Hooks kept static (do not animate)
- `#map-lamps`, `#map-trees`, `#map-traffic`, `#map-bloom`, `#map-buildings`, `#map-labels`: **static**.
  - Why: moving baked static car-light dots or trees looks jittery in SVG and adds GPU layer pressure on a 2.9 MB file. Real vehicle/route motion belongs in the MapLibre web build later.

## 4. Reduced-motion fallback (required)
Include inside the same `<style>` block:
```css
@media (prefers-reduced-motion: reduce) {
  #map-water-waves,
  #map-water-reflections,
  #map-windows-warm-a,
  #map-windows-warm-b,
  #map-windows-cool-a,
  #map-windows-cool-b,
  #map-beacons,
  #map-haze {
    animation: none !important;
    transform: none !important;
    opacity: 1 !important;
  }
}
```

## 5. File size & performance budget
- Added CSS `<style>` block: **<= 2 KB**.
- Output SVG size ceiling: **<= 3.1 MB** web (including shoreline fix), **<= 1.65 MB** mobile.
- GPU-friendly properties only: `opacity` and `transform` (`translateX`). Never animate `filter`, `stroke-dashoffset` on thousands of paths, or layout geometry.

## 6. Build & verification steps (for Hydrogen High)
1. Apply web shoreline/lake fix in `render_detail2.py` (porting `osm_ext.json` shore + water + waves + reflections + islands from `render_mobile2.py`).
2. Add the `<style>` block to both `render_detail2.py` and `render_mobile2.py`.
3. Assemble NEW output files (leave existing SVGs untouched):
   - Web: `artifacts/landing-hero-v5/landing-hero-map-motion.svg`
   - Mobile (with peek-state sheet): `artifacts/landing-hero-v6-mobile/landing-hero-mobile-motion.svg`
4. Render-check both with headless Chrome:
   - `google-chrome --headless --screenshot=web.png --window-size=1440,640 file://<abs-path>`
   - `google-chrome --headless --screenshot=mobile.png --window-size=390,760 file://<abs-path>`
5. Confirm file sizes stay within budget and `prefers-reduced-motion: reduce` rule is present in output.
