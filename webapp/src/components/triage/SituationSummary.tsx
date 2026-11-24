import type { JSX } from "react"
import type { SituationSummary } from "../../../../shared/types"

export interface SituationSummaryProps {
  summary: SituationSummary
  onLinkTap?: (elementId: string) => void
}

// Show the patient's own words and the CTAS citation before the clinical claim
// (cite, then claim) so the assessment basis is transparent, and render all strings
// as React text children so user input can never be interpreted as HTML.
export function SituationSummaryBlock({ summary, onLinkTap }: SituationSummaryProps): JSX.Element {
  return (
    <div
      className="mt-2.5 rounded-xl px-3.5 py-3 flex flex-col gap-2.5 text-xs"
      style={{
        background: "rgba(10, 29, 39, 0.88)",
        backdropFilter: "blur(16px)",
        WebkitBackdropFilter: "blur(16px)",
        border: "1px solid rgba(28, 70, 89, 0.55)",
        color: "#E2F1F5",
      }}
    >
      <div
        className="text-[11px] font-bold uppercase tracking-wider"
        style={{ color: "#7AA0B0" }}
      >
        What we understood from what you shared
      </div>

      {summary.evidence.map((item, idx) => (
        <div
          key={`${item.element_id}-${idx}`}
          className="rounded-lg p-2.5 flex flex-col gap-1.5"
          style={{
            background: "rgba(6, 18, 25, 0.65)",
            border: "1px solid rgba(28, 70, 89, 0.45)",
          }}
        >
          <blockquote
            className="pl-2.5 italic text-xs leading-relaxed"
            style={{
              borderLeft: "2px solid #48F6C1",
              color: "#E2F1F5",
            }}
          >
            {item.quote}
          </blockquote>

          <div
            className="text-[11px] leading-snug"
            style={{ color: "#85A4B1", fontFamily: "var(--font-mono)" }}
          >
            {item.source}
          </div>

          {item.source_url !== null && (
            <a
              href={item.source_url}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => onLinkTap?.(item.element_id)}
              className="text-[11px] font-semibold underline w-fit"
              style={{ color: "#48F6C1" }}
            >
              Open the manual page
            </a>
          )}

          {item.source_note !== null && (
            <div
              className="text-[10.5px] leading-snug"
              style={{ color: "#7AA0B0" }}
            >
              {item.source_note}
            </div>
          )}

          <div className="text-xs leading-snug" style={{ color: "#E2F1F5" }}>
            {item.claim}
          </div>
        </div>
      ))}

      <p className="text-xs leading-relaxed" style={{ color: "#E2F1F5" }}>
        {summary.closing}
      </p>
    </div>
  )
}
