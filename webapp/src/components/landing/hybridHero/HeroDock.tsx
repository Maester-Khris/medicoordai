import { memo } from 'react'
import { ChatText, MapPin, MapTrifold, NavigationArrow } from '@phosphor-icons/react'

interface HeroDockProps {
  addressMode: boolean
  onSelectChat: () => void
  onSelectFindAddress: () => void
  onSelectOpenMap: () => void
}

/**
 * 4-pill landing hero dock:
 * Chat | Find by address | Open map | Navigate - soon (always greyed & disabled).
 */
export const HeroDock = memo(function HeroDock({
  addressMode,
  onSelectChat,
  onSelectFindAddress,
  onSelectOpenMap,
}: HeroDockProps) {
  return (
    <div
      data-testid="hero-dock"
      className="w-full lg:w-auto rounded-2xl border border-[#1C4659]/80 bg-[#0A1D27]/88 backdrop-blur-xl p-1.5 shadow-2xl grid grid-cols-4 lg:inline-flex items-center gap-1"
    >
      <button
        type="button"
        data-testid="dock-chat"
        onClick={onSelectChat}
        className={`flex flex-col lg:flex-row items-center justify-center gap-1 lg:gap-2 px-2 lg:px-4 py-2 rounded-xl text-[11px] lg:text-xs font-medium transition-colors cursor-pointer ${
          !addressMode
            ? 'border border-[#48F6C1]/60 bg-[#0E2B37]/90 text-white'
            : 'border border-transparent text-[#A8C4D0] hover:text-white hover:bg-[#102935]/70'
        }`}
      >
        <ChatText className="w-4 h-4 text-[#48F6C1] shrink-0" />
        <span>Chat</span>
      </button>

      <button
        type="button"
        data-testid="dock-find-address"
        onClick={onSelectFindAddress}
        className={`flex flex-col lg:flex-row items-center justify-center gap-1 lg:gap-2 px-2 lg:px-4 py-2 rounded-xl text-[11px] lg:text-xs font-medium transition-colors cursor-pointer ${
          addressMode
            ? 'border border-[#00D2FF]/60 bg-[#0E2B37]/90 text-white'
            : 'border border-transparent text-[#A8C4D0] hover:text-white hover:bg-[#102935]/70'
        }`}
      >
        <MapPin className="w-4 h-4 text-[#00D2FF] shrink-0" />
        <span className="truncate">Find by address</span>
      </button>

      <button
        type="button"
        data-testid="dock-open-map"
        onClick={onSelectOpenMap}
        className="flex flex-col lg:flex-row items-center justify-center gap-1 lg:gap-2 px-2 lg:px-4 py-2 rounded-xl border border-transparent text-[11px] lg:text-xs font-medium text-[#A8C4D0] hover:text-white hover:bg-[#102935]/70 transition-colors cursor-pointer"
      >
        <MapTrifold className="w-4 h-4 text-[#A8C4D0] shrink-0" />
        <span className="truncate">Open map</span>
      </button>

      <button
        type="button"
        data-testid="dock-navigate-soon"
        disabled
        aria-disabled="true"
        className="flex flex-col lg:flex-row items-center justify-center gap-1 lg:gap-2 px-2 lg:px-4 py-2 rounded-xl border border-transparent text-[11px] lg:text-xs font-medium text-[#6B8794] opacity-55 cursor-not-allowed"
      >
        <NavigationArrow className="w-4 h-4 shrink-0" />
        <span className="truncate">Navigate - soon</span>
      </button>
    </div>
  )
})
