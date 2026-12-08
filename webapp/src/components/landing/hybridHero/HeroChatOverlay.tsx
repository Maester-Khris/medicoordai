import { memo, type FormEvent, type RefObject } from 'react'
import { ArrowRight } from '@phosphor-icons/react'
import { LookupBox } from '../LookupBox'

interface HeroChatOverlayProps {
  query: string
  onQueryChange: (value: string) => void
  onSubmit: (e: FormEvent<HTMLFormElement>) => void
  onOpenMap: () => void
  addressMode: boolean
  lookupEnabled: boolean
  onCloseAddress: () => void
  desktopInputRef: RefObject<HTMLInputElement | null>
  mobileInputRef: RefObject<HTMLInputElement | null>
}

/**
 * Real HTML/CSS interactive chat overlay:
 * - Desktop (>= 1024px): v4 floating glass chat sheet on the left.
 * - Mobile (< 1024px): v6 compact peek chat sheet above the dock (~50% map remains visible).
 */
export const HeroChatOverlay = memo(function HeroChatOverlay({
  query,
  onQueryChange,
  onSubmit,
  onOpenMap,
  addressMode,
  lookupEnabled,
  onCloseAddress,
  desktopInputRef,
  mobileInputRef,
}: HeroChatOverlayProps) {
  return (
    <>
      {/* Desktop v4 Floating Glass Chat Sheet */}
      <div className="hidden lg:flex flex-col w-[385px] rounded-2xl border border-[#1C4659]/80 bg-[#0A1D27]/84 backdrop-blur-xl shadow-2xl p-4 gap-3.5 text-[#E2F1F5]">
        <div className="flex items-center justify-between border-b border-[#1C4659]/45 pb-2.5">
          <div className="flex items-center gap-2">
            <span className="w-2 h-2 rounded-full bg-[#48F6C1]" />
            <span className="text-sm font-semibold text-white">Symptom Chat</span>
          </div>
          <span className="px-2.5 py-0.5 rounded-full text-xs font-medium text-[#00D2FF] border border-[#00D2FF]/45 bg-[#00D2FF]/10">
            moderate
          </span>
        </div>

        {/* Sample user message */}
        <div className="self-end max-w-[88%] rounded-xl border border-[#1C4659]/65 bg-[#122936]/85 px-3.5 py-2.5 text-xs text-[#E2F1F5] leading-relaxed">
          Twisted my ankle near Union Station. Swelling fast, hard to put weight on it.
        </div>

        {/* Sample MediCoord AI reply */}
        <div className="rounded-xl border border-[#1C4659]/60 bg-[#06141C]/80 px-3.5 py-3 flex flex-col gap-2 text-xs leading-relaxed">
          <div className="flex items-center gap-1.5 font-semibold text-[#48F6C1]">
            <span className="w-1.5 h-1.5 rounded-full bg-[#48F6C1]" />
            <span>MediCoord AI</span>
          </div>
          <p className="text-[#E2F1F5]">Walk-in assessment or ER can check this:</p>
          <ul className="flex flex-col gap-1 text-[#C6DCE4]">
            <li>
              • Queen St W Walk-in · <span className="text-[#48F6C1] font-medium">0.7 km · ~20 min</span>
            </li>
            <li>
              • St. Michael&apos;s Hospital · <span className="text-[#00D2FF] font-medium">1.0 km · ~35 min</span>
            </li>
          </ul>
          <button
            type="button"
            onClick={onOpenMap}
            className="self-start mt-1 text-[#48F6C1] hover:text-[#7CFAD5] font-medium transition-colors cursor-pointer"
          >
            I marked 2 options near you →
          </button>
        </div>

        {/* Real interactive input or inline address lookup */}
        {addressMode && lookupEnabled ? (
          <div className="flex flex-col gap-2">
            <div className="flex items-center justify-between text-[11px] text-[#7AA0B0]">
              <span>Find care by GTA address</span>
              <button
                type="button"
                onClick={onCloseAddress}
                className="text-[#48F6C1] hover:underline cursor-pointer"
              >
                Back to chat
              </button>
            </div>
            <LookupBox />
          </div>
        ) : (
          <form onSubmit={onSubmit} className="flex items-center gap-2 rounded-xl border border-[#1C4659]/80 bg-[#06141C]/90 pl-3.5 pr-1.5 py-1.5 focus-within:border-[#48F6C1] transition-colors">
            <input
              ref={desktopInputRef}
              data-testid="hero-chat-input-desktop"
              type="text"
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              maxLength={300}
              aria-label="Describe symptoms to start chat"
              placeholder="Describe symptoms to start chat..."
              className="flex-1 min-w-0 bg-transparent text-xs text-white placeholder-[#7AA0B0]/80 outline-none"
            />
            <button
              type="submit"
              data-testid="hero-chat-submit-desktop"
              aria-label="Start symptom chat"
              className="w-8 h-8 rounded-lg bg-[#48F6C1] hover:bg-[#3ce0ad] text-[#061219] flex items-center justify-center shrink-0 transition-colors cursor-pointer active:scale-95"
            >
              <ArrowRight className="w-4 h-4" weight="bold" />
            </button>
          </form>
        )}
      </div>

      {/* Mobile v6 Peek Chat Sheet (compact so ~50% map stays visible) */}
      <div className="flex lg:hidden flex-col w-full rounded-2xl border border-[#1C4659]/80 bg-[#0A1D27]/90 backdrop-blur-xl shadow-2xl px-3.5 pt-2 pb-3 gap-2.5 text-[#E2F1F5]">
        <div className="mx-auto w-9 h-1 rounded-full bg-[#4E6D7C]/70" aria-hidden="true" />
        <div className="flex items-center justify-between gap-2 text-xs">
          <button
            type="button"
            onClick={onOpenMap}
            className="flex items-center gap-1.5 text-left truncate cursor-pointer"
          >
            <span className="w-2 h-2 rounded-full bg-[#48F6C1] shrink-0" />
            <span className="font-semibold text-white">Twisted ankle</span>
            <span className="text-[#7AA0B0]">·</span>
            <span className="text-[#48F6C1] font-medium">2 options marked ↑</span>
          </button>
          <span className="px-2.5 py-0.5 rounded-full text-[11px] font-medium text-[#00D2FF] border border-[#00D2FF]/45 bg-[#00D2FF]/10 shrink-0">
            moderate
          </span>
        </div>

        {addressMode && lookupEnabled ? (
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center justify-between text-[11px] text-[#7AA0B0]">
              <span>Find care by GTA address</span>
              <button
                type="button"
                onClick={onCloseAddress}
                className="text-[#48F6C1] hover:underline cursor-pointer"
              >
                Back to chat
              </button>
            </div>
            <LookupBox />
          </div>
        ) : (
          <form onSubmit={onSubmit} className="flex items-center gap-2 rounded-xl border border-[#1C4659]/80 bg-[#06141C]/90 pl-3 pr-1.5 py-1.5 focus-within:border-[#48F6C1] transition-colors">
            <input
              ref={mobileInputRef}
              data-testid="hero-chat-input-mobile"
              type="text"
              value={query}
              onChange={(e) => onQueryChange(e.target.value)}
              maxLength={300}
              aria-label="Describe symptoms to start chat"
              placeholder="Describe symptoms to start chat..."
              className="flex-1 min-w-0 bg-transparent text-xs text-white placeholder-[#7AA0B0]/80 outline-none"
            />
            <button
              type="submit"
              data-testid="hero-chat-submit-mobile"
              aria-label="Start symptom chat"
              className="w-9 h-9 rounded-lg bg-[#48F6C1] hover:bg-[#3ce0ad] text-[#061219] flex items-center justify-center shrink-0 transition-colors cursor-pointer active:scale-95"
            >
              <ArrowRight className="w-4 h-4" weight="bold" />
            </button>
          </form>
        )}
      </div>
    </>
  )
})
