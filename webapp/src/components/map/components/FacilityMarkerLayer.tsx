import L from 'leaflet'
import { Marker, Popup } from 'react-leaflet'
import { useEffect, useRef } from 'react'
import type { MutableRefObject, ReactNode } from 'react'
import type { Facility, FacilityCandidate } from '../../../../../shared/types'
import { getFacilityIcon } from '../config/icons'
import { UnifiedFacilityPopup } from './UnifiedFacilityPopup'
import { useMapContext } from '../context/MapContext'
import { closeUnlessHovered } from '../../../lib/hoverPopup'

interface FacilityMarkerLayerProps {
  displayedFacilities: Facility[]
  triageCandidates:    FacilityCandidate[]
  pinnedIdRef:         MutableRefObject<string | null>
  distanceMap?:        Map<string, number>
  /** Ids whose popup opens on arrival and stays open (the nearest places of a lookup). */
  openIds?:            ReadonlySet<string>
}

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
  children:      ReactNode
}

// A marker whose popup opens once on mount and does not close when the map is clicked or another popup opens,
// so several can be open at the same time. Other markers keep the normal single-popup behaviour.
function OpenableMarker({ position, icon, eventHandlers, openOnMount, children }: OpenableMarkerProps) {
  const markerRef = useRef<L.Marker>(null)
  useEffect(() => {
    if (openOnMount) markerRef.current?.openPopup()
  }, [openOnMount])
  return (
    <Marker ref={markerRef} position={position} icon={icon} eventHandlers={eventHandlers}>
      {children}
    </Marker>
  )
}

export function FacilityMarkerLayer({ displayedFacilities, triageCandidates, pinnedIdRef, distanceMap, openIds }: FacilityMarkerLayerProps) {
  const { activeTriage, recommendedId, isMobile } = useMapContext()
  // Pending hover closes by marker id, so returning to a marker keeps its popup open.
  const closing = useRef(new Map<string, () => void>())

  const facilityHandlers = (id: string) => ({
    mouseover(e: L.LeafletMouseEvent) {
      closing.current.get(id)?.()
      if (!isMobile) {
        pinnedIdRef.current = null
        e.target.openPopup()
      }
    },
    mouseout(e: L.LeafletMouseEvent) {
      if (isMobile || openIds?.has(id)) return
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

  if (activeTriage.active) {
    return (
      <>
        {triageCandidates.map(facility => (
          <Marker
            key={facility.id ?? facility.name}
            position={[facility.lat, facility.lng]}
            icon={getFacilityIcon(facility, recommendedId, true)}
            eventHandlers={facilityHandlers(facility.id ?? facility.name)}
          >
            <Popup>
              <UnifiedFacilityPopup
                name={facility.name}
                category={facility.category}
                address={facility.address}
                lat={facility.lat}
                lng={facility.lng}
                sessionId={activeTriage.sessionId}
                distanceKm={facility.distanceKm}
              />
            </Popup>
          </Marker>
        ))}
      </>
    )
  }

  return (
    <>
      {displayedFacilities.map(facility => {
        const id = facility.id ?? facility.name
        const isOpen = openIds?.has(id) ?? false
        const popupProps = isOpen ? { autoClose: false, closeOnClick: false, autoPan: false } : {}
        return (
          <OpenableMarker
            key={`${id}:${isOpen}`}
            position={[facility.lat, facility.lng]}
            icon={getFacilityIcon(facility, null, false)}
            eventHandlers={facilityHandlers(id)}
            openOnMount={isOpen}
          >
            <Popup {...popupProps}>
              <UnifiedFacilityPopup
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
            </Popup>
          </OpenableMarker>
        )
      })}
    </>
  )
}
