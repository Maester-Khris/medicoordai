import { memo, useState } from "react"
import type { FormEvent } from "react"
import { useNavigate } from "react-router-dom"
import { useGeocode } from "../../hooks/useGeocode"
import type { GeocodeApiError } from "../../lib/geocode"
import { lookupUrl } from "../../lib/lookupAnchor"

function formatGeocodeError(error: GeocodeApiError): string {
  switch (error.code) {
    case "not_found":
      return "We could not find that in the Greater Toronto Area. Try a street address or a neighbourhood."
    case "busy": {
      const wait = error.retryAfter !== undefined ? String(error.retryAfter) : "a few"
      return `Too many lookups. Try again in ${wait} seconds.`
    }
    case "daily_cap":
      return "Lookup is busy today. Try again tomorrow, or use the chat."
    case "unavailable":
    case "network":
    case "disabled":
      return "Lookup is unavailable right now."
  }
}

export const LookupBox = memo(function LookupBox() {
  const navigate = useNavigate()
  const { status, error, submit } = useGeocode()
  const [query, setQuery] = useState("")
  const isLoading = status === "loading"

  const handleSubmit = (e: FormEvent<HTMLFormElement>): void => {
    e.preventDefault()
    const trimmed = query.trim()
    if (!trimmed) return
    void submit(trimmed).then((result) => {
      if (result) {
        // Only 4-decimal coordinates reach the URL so the typed address never appears there.
        // The place name travels in navigation state for the pin label, deliberately not in the URL.
        navigate(lookupUrl(result.lat, result.lng), { state: { label: result.label } })
      }
    })
  }

  return (
    <div className="w-full max-w-lg flex flex-col gap-2">
      <form onSubmit={handleSubmit} className="flex items-center gap-2">
        <input
          type="text"
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          maxLength={120}
          aria-label="Address or neighbourhood in the Greater Toronto Area"
          placeholder="Type an address to find care nearby"
          className="flex-1 min-w-0 h-12 px-4 rounded-xl border border-[#1C4659]/65 bg-[#0A1D27]/90 text-white placeholder-[#7AA0B0]/60 text-body-md transition-colors focus:outline-none focus:border-[#48F6C1] focus:ring-2 focus:ring-[#48F6C1]/25"
        />
        <button
          type="submit"
          disabled={isLoading}
          className="h-12 px-6 shrink-0 rounded-xl bg-[#48F6C1] hover:bg-[#3ce0ad] disabled:opacity-60 disabled:cursor-not-allowed text-[#061219] text-label-md font-semibold shadow-sm transition-all duration-250 cursor-pointer active:scale-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#48F6C1] focus-visible:ring-offset-2 focus-visible:ring-offset-[#061219]"
        >
          Find
        </button>
      </form>

      {error && (
        <p role="alert" className="text-xs text-[#FF7B93] leading-relaxed">
          {formatGeocodeError(error)}
        </p>
      )}

      <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs text-[#85A4B1]">
        <span>In an emergency, call 911.</span>
        <span>
          <a
            href="https://www.geoapify.com/"
            target="_blank"
            rel="noopener noreferrer"
            className="underline decoration-[#85A4B1]/50 hover:text-[#E2F1F5] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#48F6C1] rounded-sm"
          >
            Powered by Geoapify
          </a>
          {" · "}
          <a
            href="https://www.openstreetmap.org/copyright"
            target="_blank"
            rel="noopener noreferrer"
            className="underline decoration-[#85A4B1]/50 hover:text-[#E2F1F5] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#48F6C1] rounded-sm"
          >
            © OpenStreetMap contributors
          </a>
        </span>
      </div>
    </div>
  )
})
