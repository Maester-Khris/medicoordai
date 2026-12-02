import * as Sentry from "@sentry/react"
import { scrubCoordinates } from "./sentryScrub"

export function sentryOptions(dsn: string): Sentry.BrowserOptions & { integrations: unknown[] } {
  return {
    dsn,
    environment: import.meta.env.VITE_SENTRY_ENVIRONMENT ?? "staging",
    // No session replay: its recording stores the full page address in data the hooks below never see.
    integrations: [Sentry.browserTracingIntegration()],
    tracesSampleRate: 0.2,
    sendDefaultPii: false,
    beforeSend: event => scrubCoordinates(event),
    beforeSendTransaction: event => scrubCoordinates(event),
    beforeSendSpan: span => scrubCoordinates(span),
    beforeBreadcrumb: breadcrumb => scrubCoordinates(breadcrumb),
  }
}

export function initSentry(): void {
  const dsn = import.meta.env.VITE_SENTRY_DSN_FRONTEND
  if (!dsn) return

  Sentry.init(sentryOptions(dsn))
}
