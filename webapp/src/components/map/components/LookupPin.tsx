import type { LatLngTuple } from 'leaflet'
import { Marker, Tooltip } from 'react-leaflet'
import { lookupPinIcon } from '../config/icons'

interface LookupPinProps {
  lat: number
  lng: number
  /** The place the visitor looked up, or null when the page was opened without one. */
  label: string | null
}

/**
 * The pin from the landing page lookup. The label is a permanent tooltip below the pin: facility popups
 * open upwards, so a label under the pin is never covered by them. It is a text node, never HTML.
 */
export function LookupPin({ lat, lng, label }: LookupPinProps) {
  const position: LatLngTuple = [lat, lng]
  return (
    // Without its own click listener Leaflet hands the tap to the map, which would replace the pin and leave the view.
    <Marker position={position} icon={lookupPinIcon} eventHandlers={{ click: () => {} }}>
      <Tooltip permanent direction="bottom" offset={[0, 2]} className="proximity-pin-tooltip">
        {/* max-content stops Leaflet's tooltip box from squeezing the label to one word per line; wraps past 220px. */}
        <span style={{
          fontSize: 12,
          fontWeight: 700,
          color: '#0A1D27',
          display: 'block',
          width: 'max-content',
          maxWidth: 220,
          whiteSpace: 'normal',
        }}>
          {label ? `Near ${label}` : 'Searched location'}
        </span>
      </Tooltip>
    </Marker>
  )
}
