import L from 'leaflet'

export type RingLevel = 'highlight' | 'focus'

export function withHighlightRing(icon: L.DivIcon, level: RingLevel): L.DivIcon {
  const originalHtml = String(icon.options.html ?? '')
  const focused = level === 'focus'
  const ringSize = focused ? 38 : 30
  const ringBorder = focused ? '4px solid #E2F1F5' : '3px solid #48F6C1'
  const ringShadow = focused ? '0 0 12px #48F6C1' : '0 0 8px #48F6C1'

  const ringHtml = `<span style="position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);border-radius:50%;pointer-events:none;width:${ringSize}px;height:${ringSize}px;border:${ringBorder};box-shadow:${ringShadow};"></span>`

  const wrapperHtml = `<div data-highlight="true"${focused ? ' data-focused="true"' : ''} style="position:relative;width:100%;height:100%">${originalHtml}${ringHtml}</div>`

  return L.divIcon({
    ...icon.options,
    html: wrapperHtml,
  })
}
