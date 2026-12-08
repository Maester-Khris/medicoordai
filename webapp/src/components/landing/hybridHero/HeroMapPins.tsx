import { memo } from 'react'

interface HeroMapPinsProps {
  onOpenMap: () => void
}

/**
 * Sample glowing mint-to-cyan route and clickable facility chips positioned over the
 * static Toronto dusk map. Clicking any facility chip transitions into the live MapLibre app.
 */
export const HeroMapPins = memo(function HeroMapPins({ onOpenMap }: HeroMapPinsProps) {
  return (
    <div className="absolute inset-0 pointer-events-none z-10 overflow-hidden">
      {/* Desktop route + pins (matches 1440x640 viewBox) */}
      <svg
        viewBox="0 0 1440 640"
        preserveAspectRatio="xMidYMid slice"
        className="hidden lg:block absolute inset-0 w-full h-full"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="hero-route-desktop" x1="791" y1="442" x2="652" y2="231" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#00D2FF" />
            <stop offset="100%" stopColor="#48F6C1" />
          </linearGradient>
          <filter id="hero-route-glow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="5" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Glowing sample route: Union Station -> Queen St W Walk-in Clinic */}
        <g opacity="0.38">
          <path
            d="M 791 442 L 764 442 Q 752 442 747 429 L 699 245 Q 694 231 681 231 L 652 231"
            fill="none"
            stroke="url(#hero-route-desktop)"
            strokeWidth="6"
            strokeLinecap="round"
            strokeLinejoin="round"
            pathLength="1"
            filter="url(#hero-route-glow)"
            className="hero-route-draw"
          />
        </g>
        <path
          d="M 791 442 L 764 442 Q 752 442 747 429 L 699 245 Q 694 231 681 231 L 652 231"
          fill="none"
          stroke="url(#hero-route-desktop)"
          strokeWidth="2.5"
          strokeLinecap="round"
          strokeLinejoin="round"
          pathLength="1"
          className="hero-route-draw"
        />
        {/* Live flowing light shimmer along sample route */}
        <g className="hero-route-flow-window">
          <path
            d="M 791 442 L 764 442 Q 752 442 747 429 L 699 245 Q 694 231 681 231 L 652 231"
            fill="none"
            stroke="#E2FFF6"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeDasharray="14 42"
            opacity="0.72"
            className="hero-route-flow"
          />
        </g>

        {/* Union Station origin pin */}
        <circle cx="791" cy="442" r="11" fill="#00D2FF" fillOpacity="0.18" stroke="#00D2FF" strokeWidth="1.8" className="hero-pin-ring" />
        <circle cx="791" cy="442" r="8" fill="#061219" stroke="#00D2FF" strokeWidth="2.5" />
        <circle cx="791" cy="442" r="3.5" fill="#E2F1F5" className="hero-pin-core" />

        {/* Queen St W Walk-in Clinic pin */}
        <line x1="652" y1="205" x2="652" y2="220" stroke="#48F6C1" strokeWidth="1.2" className="hero-stem-enter-a" />
        <circle cx="652" cy="231" r="12" fill="#48F6C1" fillOpacity="0.18" stroke="#48F6C1" strokeWidth="1.8" className="hero-pin-ring-clinic" />
        <circle cx="652" cy="231" r="9.5" fill="#061219" stroke="#48F6C1" strokeWidth="2.5" />
        <circle cx="652" cy="231" r="3.5" fill="#48F6C1" className="hero-pin-core" />

        {/* St. Michael's Hospital pin */}
        <line x1="1116" y1="181" x2="1116" y2="196" stroke="#00D2FF" strokeWidth="1.2" className="hero-stem-enter-b" />
        <circle cx="1116" cy="208" r="11.5" fill="#00D2FF" fillOpacity="0.18" stroke="#00D2FF" strokeWidth="1.8" className="hero-pin-ring-hospital" />
        <circle cx="1116" cy="208" r="9" fill="#061219" stroke="#00D2FF" strokeWidth="2.5" />
        <circle cx="1116" cy="208" r="3.5" fill="#00D2FF" className="hero-pin-core" />

        {/* Desktop clickable HTML chips pixel-locked to pin coordinates across all viewport sizes */}
        <foreignObject x="526" y="138" width="265" height="68" className="overflow-visible">
          <button
            type="button"
            onClick={onOpenMap}
            className="hero-card-enter-a pointer-events-auto text-left rounded-xl border border-[#48F6C1]/55 bg-[#0A1D27]/90 backdrop-blur-md px-4 py-2.5 shadow-xl hover:border-[#48F6C1] hover:bg-[#0D2532]/95 transition-colors cursor-pointer"
          >
            <div className="flex items-center gap-2 text-sm font-bold text-white leading-tight whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-[#48F6C1] shrink-0" />
              <span>Queen St W Walk-in Clinic</span>
            </div>
            <div className="text-xs font-medium text-[#48F6C1] mt-1 whitespace-nowrap">0.7 km · ~20 min wait</div>
          </button>
        </foreignObject>

        <foreignObject x="1002" y="114" width="235" height="68" className="overflow-visible">
          <button
            type="button"
            onClick={onOpenMap}
            className="hero-card-enter-b pointer-events-auto text-left rounded-xl border border-[#1C4659]/80 bg-[#0A1D27]/90 backdrop-blur-md px-4 py-2.5 shadow-xl hover:border-[#00D2FF]/70 hover:bg-[#0D2532]/95 transition-colors cursor-pointer"
          >
            <div className="flex items-center gap-2 text-sm font-bold text-white leading-tight whitespace-nowrap">
              <span className="w-2 h-2 rounded-full bg-[#00D2FF] shrink-0" />
              <span>St. Michael&apos;s Hospital</span>
            </div>
            <div className="text-xs font-medium text-[#00D2FF] mt-1 whitespace-nowrap">1.0 km · ~35 min wait</div>
          </button>
        </foreignObject>

        <foreignObject x="812" y="426" width="210" height="36" className="overflow-visible">
          <div className="inline-block rounded-full border border-[#1C4659]/75 bg-[#0A1D27]/90 backdrop-blur-md px-3.5 py-1.5 text-xs font-medium text-[#E2F1F5] shadow-lg whitespace-nowrap">
            you are here · Union Station
          </div>
        </foreignObject>
      </svg>

      {/* Mobile route + pins (matches 390x760 viewBox) */}
      <svg
        viewBox="0 0 390 760"
        preserveAspectRatio="xMidYMid slice"
        className="block lg:hidden absolute inset-0 w-full h-full"
        aria-hidden="true"
      >
        <defs>
          <linearGradient id="hero-route-mobile" x1="146" y1="309" x2="95" y2="236" gradientUnits="userSpaceOnUse">
            <stop offset="0%" stopColor="#00D2FF" />
            <stop offset="100%" stopColor="#48F6C1" />
          </linearGradient>
          <filter id="hero-route-glow-m" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="4" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        <g opacity="0.4">
          <path
            d="M 146 309 L 128 309 Q 119 309 115 299 L 101 244 Q 98 236 95 236"
            fill="none"
            stroke="url(#hero-route-mobile)"
            strokeWidth="5"
            strokeLinecap="round"
            strokeLinejoin="round"
            pathLength="1"
            filter="url(#hero-route-glow-m)"
            className="hero-route-draw"
          />
        </g>
        <path
          d="M 146 309 L 128 309 Q 119 309 115 299 L 101 244 Q 98 236 95 236"
          fill="none"
          stroke="url(#hero-route-mobile)"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
          pathLength="1"
          className="hero-route-draw"
        />
        <g className="hero-route-flow-window">
          <path
            d="M 146 309 L 128 309 Q 119 309 115 299 L 101 244 Q 98 236 95 236"
            fill="none"
            stroke="#E2FFF6"
            strokeWidth="2.4"
            strokeLinecap="round"
            strokeDasharray="12 44"
            opacity="0.72"
            className="hero-route-flow"
          />
        </g>

        {/* Union Station origin pin */}
        <circle cx="146" cy="309" r="9.5" fill="#00D2FF" fillOpacity="0.18" stroke="#00D2FF" strokeWidth="1.6" className="hero-pin-ring" />
        <circle cx="146" cy="309" r="7" fill="#061219" stroke="#00D2FF" strokeWidth="2.2" />
        <circle cx="146" cy="309" r="3" fill="#E2F1F5" className="hero-pin-core" />

        {/* Queen St W Walk-in Clinic pin */}
        <circle cx="95" cy="236" r="10.5" fill="#48F6C1" fillOpacity="0.18" stroke="#48F6C1" strokeWidth="1.6" className="hero-pin-ring-clinic" />
        <circle cx="95" cy="236" r="8.5" fill="#061219" stroke="#48F6C1" strokeWidth="2.2" />
        <circle cx="95" cy="236" r="3" fill="#48F6C1" className="hero-pin-core" />

        {/* St. Michael's Hospital pin */}
        <circle cx="285" cy="210" r="10" fill="#00D2FF" fillOpacity="0.18" stroke="#00D2FF" strokeWidth="1.6" className="hero-pin-ring-hospital" />
        <circle cx="285" cy="210" r="8" fill="#061219" stroke="#00D2FF" strokeWidth="2.2" />
        <circle cx="285" cy="210" r="3" fill="#00D2FF" className="hero-pin-core" />
      </svg>

      {/* Mobile clickable HTML facility chips (kept inside top ~50% visible map zone) */}
      <div className="block lg:hidden absolute inset-0">
        <button
          type="button"
          onClick={onOpenMap}
          className="hero-card-enter-a pointer-events-auto absolute left-3.5 top-[20.5%] text-left rounded-xl border border-[#48F6C1]/55 bg-[#0A1D27]/90 backdrop-blur-md px-3 py-2 shadow-xl active:scale-95 transition-transform cursor-pointer"
        >
          <div className="flex items-center gap-1.5 text-xs font-bold text-white leading-tight">
            <span className="w-2 h-2 rounded-full bg-[#48F6C1] shrink-0" />
            <span>Queen St W Walk-in Clinic</span>
          </div>
          <div className="text-[11px] font-medium text-[#48F6C1] mt-0.5">0.7 km · ~20 min wait</div>
        </button>

        <button
          type="button"
          onClick={onOpenMap}
          className="hero-card-enter-b pointer-events-auto absolute right-3.5 top-[30%] text-left rounded-xl border border-[#1C4659]/80 bg-[#0A1D27]/90 backdrop-blur-md px-3 py-2 shadow-xl active:scale-95 transition-transform cursor-pointer"
        >
          <div className="flex items-center gap-1.5 text-xs font-bold text-white leading-tight">
            <span className="w-2 h-2 rounded-full bg-[#00D2FF] shrink-0" />
            <span>St. Michael&apos;s Hospital</span>
          </div>
          <div className="text-[11px] font-medium text-[#00D2FF] mt-0.5">1.0 km · ~35 min wait</div>
        </button>

        <div className="absolute right-6 top-[41.5%] rounded-full border border-[#1C4659]/75 bg-[#0A1D27]/90 backdrop-blur-md px-3 py-1 text-[11px] font-medium text-[#E2F1F5] shadow-lg">
          you are here · Union Station
        </div>
      </div>
    </div>
  )
})
