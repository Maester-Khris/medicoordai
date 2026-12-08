import { useRef, useState, type FormEvent } from 'react'
import { useNavigate } from 'react-router-dom'
import { HeroMapPins } from './HeroMapPins'
import { HeroChatOverlay } from './HeroChatOverlay'
import { HeroDock } from './HeroDock'

interface HybridHeroProps {
  lookupEnabled: boolean
}

/**
 * Option 2 (Hybrid) Toronto dusk landing hero:
 * - Layer 1: Static WebP map base (desktop 1440x640, mobile 390x760)
 * - Layer 2: Lightweight CSS-animated SVG overlay (prefers-reduced-motion compliant)
 * - Layer 3: Sample glowing route + clickable facility chips
 * - Layer 4: Real HTML/CSS overlays (headline, desktop v4 glass sheet, mobile v6 peek sheet,
 *            4-pill dock, disclaimer footer, OSM attribution)
 * Clicking Open map, a facility chip, Find by address, or submitting chat transitions to /app.
 */
export function HybridHero({ lookupEnabled }: HybridHeroProps) {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [addressMode, setAddressMode] = useState(false)
  const desktopInputRef = useRef<HTMLInputElement | null>(null)
  const mobileInputRef = useRef<HTMLInputElement | null>(null)

  const handleOpenMap = () => {
    navigate('/app')
  }

  const handleChatSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault()
    const trimmed = query.trim()
    if (trimmed) {
      navigate('/app', { state: { initialPrompt: trimmed } })
    } else {
      navigate('/app')
    }
  }

  const handleSelectChat = () => {
    setAddressMode(false)
    desktopInputRef.current?.focus()
    mobileInputRef.current?.focus()
  }

  const handleSelectFindAddress = () => {
    if (!lookupEnabled) {
      navigate('/app')
      return
    }
    setAddressMode((prev) => !prev)
  }

  return (
    <section
      aria-label="Toronto dusk health coordination map hero"
      className="relative w-full overflow-hidden bg-[#061219] border-b border-[#132A37]/80 min-h-[calc(100svh-4rem)] lg:min-h-[max(calc(100svh-4rem),640px)] flex flex-col"
    >
      {/* Layer 1: Static WebP map base */}
      <picture className="absolute inset-0 w-full h-full pointer-events-none select-none">
        <source media="(min-width: 1024px)" srcSet="/hero/toronto-dusk-desktop.webp" type="image/webp" />
        <img
          src="/hero/toronto-dusk-mobile.webp"
          alt=""
          fetchPriority="high"
          decoding="async"
          className="w-full h-full object-cover"
        />
      </picture>

      {/* Layer 2: Lightweight CSS-animated SVG atmosphere overlay (prefers-reduced-motion inside SVG) */}
      <picture aria-hidden="true" className="absolute inset-0 w-full h-full pointer-events-none select-none">
        <source media="(min-width: 1024px)" srcSet="/hero/toronto-dusk-desktop-motion.svg" type="image/svg+xml" />
        <img
          src="/hero/toronto-dusk-mobile-motion.svg"
          alt=""
          aria-hidden="true"
          className="w-full h-full object-cover"
        />
      </picture>

      {/* Subtle top readability vignette */}
      <div
        aria-hidden="true"
        className="absolute inset-x-0 top-0 h-44 bg-gradient-to-b from-[#061219]/85 via-[#061219]/40 to-transparent pointer-events-none z-[5]"
      />

      {/* Layer 3: Sample glowing route & clickable facility chips */}
      <HeroMapPins onOpenMap={handleOpenMap} />

      {/* Layer 4: Real HTML/CSS interactive overlays */}
      <div className="relative z-20 flex-1 w-full max-w-[1440px] mx-auto px-4 lg:px-10 pt-5 lg:pt-6 pb-3 lg:pb-3.5 flex flex-col justify-between">
        {/* Headline block */}
        <div className="flex flex-col gap-1 max-w-4xl">
          <h1 className="text-[28px] sm:text-4xl lg:text-[42px] font-extrabold tracking-tight leading-[1.08] text-white">
            Describe symptoms.{' '}
            <span className="text-[#48F6C1] block sm:inline">Route to Toronto care.</span>
          </h1>
          <p className="text-xs sm:text-sm text-[#A8C4D0] leading-relaxed max-w-2xl">
            Toronto health coordination demo — describe what you feel in chat to see nearby care on the map.
          </p>
        </div>

        {/* Middle spacer on mobile (~50% map visible) / left glass sheet on desktop */}
        <div className="flex-1 flex flex-col justify-end lg:justify-center py-3 lg:py-2.5">
          {/* Mobile OSM attribution sits just above the peek sheet, matching approved v6 render */}
          <div className="flex lg:hidden justify-end mb-1.5">
            <a
              href="https://www.openstreetmap.org/copyright"
              target="_blank"
              rel="noopener noreferrer"
              className="px-2 py-0.5 rounded-md bg-[#061219]/75 text-[10px] text-[#8FAAB7] hover:text-white transition-colors"
            >
              © OpenStreetMap contributors
            </a>
          </div>

          <HeroChatOverlay
            query={query}
            onQueryChange={setQuery}
            onSubmit={handleChatSubmit}
            onOpenMap={handleOpenMap}
            addressMode={addressMode}
            lookupEnabled={lookupEnabled}
            onCloseAddress={() => setAddressMode(false)}
            desktopInputRef={desktopInputRef}
            mobileInputRef={mobileInputRef}
          />
        </div>

        {/* Bottom Dock + Footer / Attribution */}
        <div className="flex flex-col gap-2.5 lg:gap-2">
          <div className="flex justify-center">
            <HeroDock
              addressMode={addressMode}
              onSelectChat={handleSelectChat}
              onSelectFindAddress={handleSelectFindAddress}
              onSelectOpenMap={handleOpenMap}
            />
          </div>

          <div className="flex items-center justify-center lg:justify-between text-[11px] text-[#7AA0B0]">
            <span>Guest demo. Not medical advice. In an emergency call 911.</span>
            <a
              href="https://www.openstreetmap.org/copyright"
              target="_blank"
              rel="noopener noreferrer"
              className="hidden lg:inline px-2 py-0.5 rounded-md bg-[#061219]/70 text-[#8FAAB7] hover:text-white transition-colors"
            >
              © OpenStreetMap contributors
            </a>
          </div>
        </div>
      </div>
    </section>
  )
}
