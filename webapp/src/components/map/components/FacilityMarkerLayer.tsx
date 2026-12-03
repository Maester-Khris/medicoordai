import L from 'leaflet'
import { Marker, Popup } from 'react-leaflet'
import { useEffect, useRef } from 'react'
import type { MutableRefObject, ReactNode } from 'react'
import type { Facility, FacilityCandidate } from '../../../../../shared/types'
import { getFacilityIcon, withCountBadge } from '../config/icons'
import { withHighlightRing } from '../config/highlightRing'
import { groupByLocation } from '../../../lib/groupByLocation'
import { UnifiedFacilityPopup } from './UnifiedFacilityPopup'
import { useMapContext } from '../context/MapContext'
import { closeUnlessHovered } from '../../../lib/hoverPopup'

interface FacilityMarkerLayerProps {
  displayedFacilities: Facility[]
  triageCandidates:    FacilityCandidate[]
  pinnedIdRef:         MutableRefObject<string | null>
  distanceMap?:        Map<string, number>
  /** Ids whose popup opens on arrival (the nearest place of a lookup). */
  openIds?:            ReadonlySet<string>
  /** Pixels covered at the top (controls) and bottom (sheet, buttons) that a popup must stay clear of. */
  popupPadding?:       { top: number; bottom: number }
  /** Places a map plan emphasized: they get a ring. */
  highlightedIds?:     ReadonlySet<string>
  /** The place a map plan focused: stronger ring, drawn on top, its popup entry in bold. */
  focusedId?:          string | null
}

// Several places in one popup scroll inside this height.
const GROUP_POPUP_MAX_HEIGHT = 240
// Long enough for the map fit that follows a change to finish moving.
const SETTLE_MS = 700

interface MarkerHandlers {
  mouseover(e: L.LeafletMouseEvent): void
  mouseout(e: L.LeafletMouseEvent): void
  click(): void
  popupclose(): void
}

interface OpenableMarkerProps {
  position:      [number, number]
  icon:          L.DivIcon
  eventHandlers: MarkerHandlers
  openOnMount:   boolean
  /** Changes with the set of drawn places, when the map refits and the open popup must be brought back into view. */
  settleKey:     string
  popupPadding:  { top: number; bottom: number }
  zIndexOffset:  number
  children:      ReactNode
  title?:        string
  alt?:          string
}

// A marker whose popup opens on arrival. It behaves like any other popup afterwards: one open at a time.
function OpenableMarker({ position, icon, eventHandlers, openOnMount, settleKey, popupPadding, zIndexOffset, children, title, alt }: OpenableMarkerProps) {
  const markerRef = useRef<L.Marker>(null)
  // react-leaflet reads popup options only when the popup is created; the controls grow after that.
  const { top, bottom } = popupPadding
  useEffect(() => {
    const options = markerRef.current?.getPopup?.()?.options
    if (options) Object.assign(options, { autoPanPaddingTopLeft: [10, top], autoPanPaddingBottomRight: [10, bottom] })
  }, [top, bottom])
  useEffect(() => {
    if (openOnMount) markerRef.current?.openPopup()
  }, [openOnMount])
  useEffect(() => {
    if (!openOnMount) return
    const timer = setTimeout(() => {
      const popup = markerRef.current?.getPopup?.()
      if (!popup?.isOpen()) return
      // Leaflet 1.9.4 skips the first pan request after one it made itself; clear that so update() pans into view.
      Object.assign(popup, { _autopanning: false })
      popup.update()
    }, SETTLE_MS)
    return () => clearTimeout(timer)
  }, [openOnMount, settleKey])
  return (
    <Marker ref={markerRef} position={position} icon={icon} eventHandlers={eventHandlers} zIndexOffset={zIndexOffset} title={title} alt={alt}>
      {children}
    </Marker>
  )
}

function GroupContent({ children, count }: { children: ReactNode; count: number }) {
  if (count === 1) return <>{children}</>
  return (
    <>
      <p style={{ fontSize: 11, fontWeight: 700, color: '#3D3A35', margin: '0 0 6px' }}>{`${count} places at this location`}</p>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>{children}</div>
    </>
  )
}

// Mixed types get the neutral marker, so one type's colour never stands for all of them.
function groupIcon<T extends { category: string }>(group: T[], iconFor: (place: T) => L.DivIcon, lead: T): L.DivIcon {
  if (group.length === 1) return iconFor(lead)
  const mixed = group.some(place => place.category !== lead.category)
  return withCountBadge(iconFor(mixed ? { ...lead, category: 'mixed' } : lead), group.length)
}

function escapeAttr(value: string): string {
  return value
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
}

function withAriaLabel(icon: L.DivIcon, label: string): L.DivIcon {
  const escaped = escapeAttr(label)
  const innerHtml = String(icon.options.html ?? '')
  const html = `<div role="img" aria-label="${escaped}" style="width:100%;height:100%">${innerHtml}</div>`
  return L.divIcon({
    ...icon.options,
    html,
  })
}

function markerName(names: string[]): string {
  if (names.length === 1) return names[0]
  return `${names.length} places at this location`
}

export function FacilityMarkerLayer({ displayedFacilities, triageCandidates, pinnedIdRef, distanceMap, openIds, popupPadding = { top: 0, bottom: 0 }, highlightedIds, focusedId }: FacilityMarkerLayerProps) {
  const { activeTriage, recommendedId, isMobile } = useMapContext()
  // Pending hover closes by marker id, so returning to a marker keeps its popup open.
  const closing = useRef(new Map<string, () => void>())

  const facilityHandlers = ([id, ...others]: string[]) => ({
    mouseover(e: L.LeafletMouseEvent) {
      closing.current.get(id)?.()
      if (!isMobile) {
        pinnedIdRef.current = null
        e.target.openPopup()
      }
    },
    mouseout(e: L.LeafletMouseEvent) {
      if (isMobile || [id, ...others].some(each => openIds?.has(each))) return
      closing.current.get(id)?.()
      closing.current.set(id, closeUnlessHovered(e.target, () => pinnedIdRef.current === id))
    },
    click() {
      pinnedIdRef.current = id
    },
    popupclose() {
      if (pinnedIdRef.current === id) pinnedIdRef.current = null
    },
  })

  const panProps = {
    autoPan: true,
    autoPanPaddingTopLeft: [10, popupPadding.top] as [number, number],
    autoPanPaddingBottomRight: [10, popupPadding.bottom] as [number, number],
  }
  const sizeProps = (count: number) => (count > 1 ? { maxHeight: GROUP_POPUP_MAX_HEIGHT } : {})

  if (activeTriage.active) {
    return (
      <>
        {groupByLocation(triageCandidates).map(group => {
          // The recommended place keeps its marker even when it shares a building.
          const lead = group.find(f => f.id === recommendedId) ?? group[0]
          const id = lead.id ?? lead.name
          const names = group.map(f => f.name)
          const name = markerName(names)
          const baseIcon = groupIcon(group, f => getFacilityIcon(f, recommendedId, true), lead)
          const iconWithAria = withAriaLabel(baseIcon, name)
          return (
            <Marker
              key={id}
              position={[lead.lat, lead.lng]}
              icon={iconWithAria}
              eventHandlers={facilityHandlers([id])}
              title={name}
              alt={name}
            >
              <Popup {...panProps} {...sizeProps(group.length)}>
                <GroupContent count={group.length}>
                  {group.map(facility => (
                    <UnifiedFacilityPopup
                      key={facility.id ?? facility.name}
                      name={facility.name}
                      category={facility.category}
                      address={facility.address}
                      lat={facility.lat}
                      lng={facility.lng}
                      sessionId={activeTriage.sessionId}
                      distanceKm={facility.distanceKm}
                    />
                  ))}
                </GroupContent>
              </Popup>
            </Marker>
          )
        })}
      </>
    )
  }

  // A new set of places or taller controls refit the map, so the open popup has to be brought back into view.
  const settleKey = `${displayedFacilities.map(f => f.id ?? f.name).join(',')}:${popupPadding.top}:${popupPadding.bottom}`

  return (
    <>
      {groupByLocation(displayedFacilities).map(group => {
        const lead = group[0]
        const ids = group.map(f => f.id ?? f.name)
        const isOpen = ids.some(id => openIds?.has(id))
        const focused = focusedId != null && ids.includes(focusedId)
        const highlighted = !focused && ids.some(id => highlightedIds?.has(id))
        const baseIcon = groupIcon(group, f => getFacilityIcon(f, null, false), lead)
        const iconWithRing = focused || highlighted ? withHighlightRing(baseIcon, focused ? 'focus' : 'highlight') : baseIcon
        const names = group.map(f => f.name)
        const name = markerName(names)
        const iconWithAria = withAriaLabel(iconWithRing, name)
        return (
          <OpenableMarker
            key={`${ids.join('+')}:${isOpen}`}
            position={[lead.lat, lead.lng]}
            icon={iconWithAria}
            eventHandlers={facilityHandlers(ids)}
            openOnMount={isOpen}
            settleKey={settleKey}
            popupPadding={popupPadding}
            zIndexOffset={focused ? 1000 : highlighted ? 500 : 0}
            title={name}
            alt={name}
          >
            <Popup {...panProps} {...sizeProps(group.length)}>
              <GroupContent count={group.length}>
                {group.map(facility => {
                  const entry = (
                    <UnifiedFacilityPopup
                      key={facility.id ?? facility.name}
                      name={facility.name}
                      category={facility.category}
                      address={facility.address}
                      lat={facility.lat}
                      lng={facility.lng}
                      sessionId={activeTriage.sessionId}
                      phone={facility.phone}
                      weekday_hours={facility.weekday_hours}
                      wait_minutes={facility.wait_minutes}
                      raw_wait={facility.raw_wait}
                      predicted={facility.predicted}
                      distanceKm={facility.id ? distanceMap?.get(facility.id) : undefined}
                    />
                  )
                  return focusedId != null && facility.id === focusedId
                    ? <div key={facility.id} data-focused="true" style={{ fontWeight: 700 }}>{entry}</div>
                    : entry
                })}
              </GroupContent>
            </Popup>
          </OpenableMarker>
        )
      })}
    </>
  )
}
