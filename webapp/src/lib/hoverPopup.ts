/** Time the pointer has to get from a marker to its popup before the popup closes. */
export const HOVER_CLOSE_DELAY_MS = 300

interface HoverMarker {
  getPopup(): { getElement(): HTMLElement | undefined } | undefined
  closePopup(): unknown
}

// The popup is not part of the marker, so leaving the marker must not close it straight away:
// its links would be unreachable. Returns a cancel function for when the pointer comes back.
export function closeUnlessHovered(marker: HoverMarker, isPinned: () => boolean): () => void {
  let cancelled = false
  let timer: ReturnType<typeof setTimeout>
  const attempt = () => {
    if (cancelled || isPinned()) return
    const element = marker.getPopup()?.getElement()
    if (element?.matches(":hover")) {
      element.addEventListener("mouseleave", schedule, { once: true })
      return
    }
    marker.closePopup()
  }
  function schedule() {
    timer = setTimeout(attempt, HOVER_CLOSE_DELAY_MS)
  }
  schedule()
  return () => { cancelled = true; clearTimeout(timer) }
}
