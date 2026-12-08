import 'leaflet/dist/leaflet.css'
import { memo, useCallback, useEffect, useLayoutEffect, useState, useRef, useMemo } from 'react'
import L from 'leaflet'
import { useLocation } from 'react-router-dom'
import { MapContainer, TileLayer, Marker, Tooltip, Popup, CircleMarker } from 'react-leaflet'
import { useMapEvents } from 'react-leaflet'
import type { Facility, MapViewState, TravelModeKey, TriageUIState } from '../../../../shared/types'
import { useBreakpoint } from '../../hooks/useBreakpoint'
import { useConfig } from '../../hooks/useConfig'
import { cnTowerPos, cartoTileUrl, INACTIVE_TRIAGE, buildTriageCandidates } from './config/constants'
import { cnTowerIcon, userIcon, manualPinIcon } from './config/icons'
import { useGeolocation } from '../../hooks/useGeolocation'
import { useAnchor } from '../../hooks/useAnchor'
import { LOOKUP_PROXIMITY, readLookupAnchor, type LookupAnchor } from '../../lib/lookupAnchor'
import { useLookupShown } from '../../hooks/useLookupShown'
import { useProximitySearch } from '../../hooks/useProximitySearch'
import { useMap } from 'react-leaflet'
import { type CategoryFilter, FILTER_OPTIONS } from './config/categories'
import { PROXIMITY_OPTIONS, coveringPreset, isCustomRadius, radiusKmForOption } from './config/proximity'
import { defaultMapView } from '../../lib/mapView'
import { MapProvider } from './context/MapContext'
import { MapFitBounds } from './layers/MapFitBounds'
import { MapSizeGuard } from './layers/MapSizeGuard'
import { RoadRouteLayer } from './layers/RoadRouteLayer'
import { FacilityMarkerLayer } from './components/FacilityMarkerLayer'
import { FacilityLegend } from './components/FacilityLegend'
import { NearestSummary } from './components/NearestSummary'
import { LookupPin } from './components/LookupPin'
import { NEARBY_LIMIT, NEAREST_LIMIT, nextNearestLimit, readPinLabel, selectNearest } from '../../lib/nearestFirst'
import type { HighlightRequest } from '../../lib/highlightRequest'
import { isOpen24h, isOpenWeekends, isOpenNow } from '../../utils/hoursUtils'
import { meetsWaitTimeFilter } from '../../utils/waitTimeUtils'

interface MapPanelProps {
  facilities: Facility[]
  facilitiesLoading: boolean
  triage?: TriageUIState
  verticalLegend?: boolean
  sizeVersion?: number
  onClear?: () => void
  onModeChange?: (mode: TravelModeKey) => void
  /** Facility chosen from the mobile list: the map flies to it and rings it, on every new request. */
  highlightRequest?: HighlightRequest | null
  /** Height of the mobile bottom sheet at rest: map controls sit above it so it never covers them. */
  bottomInset?: number
  /** False when the legend would not fit above the sheet (short landscape phones). */
  showLegend?: boolean
  /** Optional updated lookup pin from the inline rail address input (updates the map in place without reloading). */
  lookupAnchorOverride?: LookupAnchor | null
  /** Optional updated place label from the inline rail address input. */
  lookupLabelOverride?: string | null
  /** Shown place IDs in distance order while the nearest view is on and loaded; null otherwise. */
  onNearestPlaces?: (ids: string[] | null) => void
  /** Filters, highlight and viewport held by the parent (map navigation, chat-restore). Without it the panel keeps its own, as before. */
  mapView?: MapViewState
  onMapViewChange?: (view: MapViewState) => void
}

// Short labels for filter chips
const CHIP_LABEL: Record<CategoryFilter, string> = {
  all: 'All',
  hospital: 'Hospital',
  ambulatory: 'Community care',
  residential: 'Residential',
}

// memo: the mobile layout re-renders on every keystroke; without it every marker icon is rebuilt each time.
export const MapPanel = memo(function MapPanel({ facilities, facilitiesLoading, triage, verticalLegend = false, sizeVersion = 0, onClear, onModeChange, highlightRequest = null, bottomInset = 0, showLegend = true, lookupAnchorOverride, lookupLabelOverride, onNearestPlaces, mapView, onMapViewChange }: MapPanelProps) {
  const config = useConfig()
  const isMobile = useBreakpoint()
  const pinnedIdRef = useRef<string | null>(null)

  const activeTriage = triage ?? INACTIVE_TRIAGE
  const triageCandidates = buildTriageCandidates(activeTriage)
  const recommendedId = activeTriage.recommendedFacilityId

  const travelMode = activeTriage.travelMode
  const routeLoading = activeTriage.routeLoading

  const geo = useGeolocation()

  // Read once from the URL on arrival, or take the live override when the visitor updates their address from the rail.
  const [initialLookupAnchor] = useState(readLookupAnchor)
  const lookupAnchor = lookupAnchorOverride !== undefined ? lookupAnchorOverride : initialLookupAnchor

  // Filters, highlight and viewport are one MapViewState: the parent's when it passes `mapView`, else the panel's own.
  // A pin from the lookup starts with a radius: that is what centres the map there and lists nearby care.
  const controlled = mapView !== undefined && onMapViewChange !== undefined
  const [localView, setLocalView] = useState<MapViewState>(() => ({
    ...defaultMapView(),
    radius_km: lookupAnchor ? radiusKmForOption(LOOKUP_PROXIMITY) : null,
    nearestMode: lookupAnchor !== null,
  }))
  const view = controlled ? mapView : localView
  const viewRef = useRef(view)
  viewRef.current = view
  // Several edits in one handler build on each other until the parent renders the result.
  const pendingRef = useRef<MapViewState | null>(null)
  pendingRef.current = null
  const patchView = useCallback((patch: Partial<MapViewState>) => {
    if (controlled) {
      const next = { ...(pendingRef.current ?? viewRef.current), ...patch }
      pendingRef.current = next
      onMapViewChange(next)
    } else {
      setLocalView(v => ({ ...v, ...patch }))
    }
  }, [controlled, onMapViewChange])

  const categoryFilter = view.categoryFilter as CategoryFilter
  const { openNow, open24h, openWeekends, waitTime, nearestMode, nearestLimit } = view
  // A custom radius (a plan's 5 km) is queried at the preset that covers it and cut to its distance by the search hook.
  const proximity = view.radius_km === null ? 'all' : coveringPreset(view.radius_km).value
  const customRadiusKm = isCustomRadius(view.radius_km) ? view.radius_km : null
  const setCategoryFilter = (value: CategoryFilter): void => patchView({ categoryFilter: value })
  const setOpenNow = (value: boolean): void => patchView({ openNow: value })
  const setOpen24h = (value: boolean): void => patchView({ open24h: value })
  const setOpenWeekends = (value: boolean): void => patchView({ openWeekends: value })
  const setWaitTime = (value: string): void => patchView({ waitTime: value })
  const setNearestMode = (value: boolean): void => patchView({ nearestMode: value })
  const setNearestLimit = (value: number): void => patchView({ nearestLimit: value })
  const highlightedSet = useMemo(() => new Set(view.highlightedIds), [view.highlightedIds])
  const activeHighlight = view.highlightRequest ?? highlightRequest

  // A parent that does not know about a lookup arrival still opens on the nearest few places, as the panel does alone.
  const lookupInitRef = useRef(false)
  useEffect(() => {
    if (lookupInitRef.current) return
    lookupInitRef.current = true
    const current = viewRef.current
    if (controlled && lookupAnchor !== null && current.radius_km === null && !current.nearestMode) {
      patchView({ radius_km: radiusKmForOption(LOOKUP_PROXIMITY), nearestMode: true })
    }
  // mount only
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const { anchor, manualPin, placePin, clearPin } = useAnchor(geo.coords, lookupAnchor)
  // Lookup arrivals open on the nearest few places (3 -> 5 -> 10); the visitor steps through them
  // with "Show more nearby", or leaves that view by changing the radius or placing their own pin.
  const routePinLabel = readPinLabel(useLocation().state)
  const lookupLabel = lookupLabelOverride !== undefined ? lookupLabelOverride : routePinLabel
  // Compared by identity: each address the visitor submits is a new object, so typing the same address
  // again still returns the map to the nearest view.
  const prevLookupAnchorRef = useRef<LookupAnchor | null>(lookupAnchor)

  useEffect(() => {
    if (lookupAnchor !== null && lookupAnchor !== prevLookupAnchorRef.current) {
      prevLookupAnchorRef.current = lookupAnchor
      placePin(lookupAnchor.lat, lookupAnchor.lng)
      patchView({ radius_km: radiusKmForOption(LOOKUP_PROXIMITY), nearestLimit: NEAREST_LIMIT, nearestMode: true })
    }
  }, [lookupAnchor, placePin, patchView])

  const isLookupVisit = lookupAnchor !== null
  // Off while triage is active so nearest view never fights the triage result's own map fit.
  const wantNearest = nearestMode && !activeTriage.active
  // Always pass categoryFilter so the API's 50-row cap applies within the chosen type.
  const { results: proximityResults, loading: proximityLoading, error: proximityError } =
    useProximitySearch(anchor, proximity, categoryFilter, customRadiusKm)
  const nearestOn = wantNearest && proximityError === null
  const limitReached = proximityResults.length >= NEARBY_LIMIT
  // The nearest view joins two fetches; until both settle there is nothing truthful to count or claim.
  const resultsPending = proximityLoading || facilitiesLoading
  // The pin keeps its label while it is still the lookup's own pin; a pin the visitor places is theirs.
  const isLookupPin = lookupAnchor !== null && manualPin !== null &&
    manualPin.lat === lookupAnchor.lat && manualPin.lng === lookupAnchor.lng
  const handleMapClick = (lat: number, lng: number): void => {
    setNearestMode(false)
    placePin(lat, lng)
  }
  const handleShowMore = (): void => {
    const next = nextNearestLimit(nearestLimit)
    if (next !== null) {
      setNearestLimit(next)
    } else {
      setNearestMode(false)
    }
  }

  const distanceMap = useMemo<Map<string, number>>(
    () => new Map(proximityResults.map(r => [r.facility_id, r.distance_m / 1000])),
    [proximityResults],
  )

  const [waitDropdownOpen, setWaitDropdownOpen] = useState(false)
  const [proxDropdownOpen, setProxDropdownOpen] = useState(false)

  const waitRef = useRef<HTMLDivElement>(null)
  const proxRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    function handleClickOutside(e: MouseEvent) {
      if (waitRef.current && !waitRef.current.contains(e.target as Node)) {
        setWaitDropdownOpen(false)
      }
      if (proxRef.current && !proxRef.current.contains(e.target as Node)) {
        setProxDropdownOpen(false)
      }
    }
    document.addEventListener('mousedown', handleClickOutside)
    return () => document.removeEventListener('mousedown', handleClickOutside)
  }, [])

  useEffect(() => {
    if (activeTriage.active && viewRef.current.categoryFilter !== 'all') patchView({ categoryFilter: 'all' })
  }, [activeTriage.active, patchView])

  const passesSubFilters = (f: Facility): boolean => {
    // Hours and wait-time filters always applied on the frontend (RPC has no hours column,
    // and wait_minutes is already annotated on every facility regardless of proximity mode)
    if (openNow      && isOpenNow(f.weekday_hours)      === false) return false
    if (open24h      && isOpen24h(f.weekday_hours)      === false) return false
    if (openWeekends && isOpenWeekends(f.weekday_hours) === false) return false
    if (!meetsWaitTimeFilter(waitTime, f.wait_minutes)) return false
    return true
  }

  // The nearby set after the hours and wait filters: what the nearest view is built from.
  const nearbyAfterFilters = useMemo(() => {
    if (!nearestOn) return []
    const byId = new Map(facilities.filter(f => f.id != null).map(f => [f.id as string, f]))
    return proximityResults.filter(r => {
      const f = byId.get(r.facility_id)
      return f !== undefined && passesSubFilters(f)
    })
  // passesSubFilters reads exactly these filter values
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [nearestOn, facilities, proximityResults, openNow, open24h, openWeekends, waitTime])

  const nearest = useMemo(
    () => selectNearest(nearbyAfterFilters, categoryFilter, nearestLimit),
    [nearbyAfterFilters, categoryFilter, nearestLimit],
  )
  // One popup at a time: only the nearest place's opens on arrival.
  const nearestIds = useMemo(() => new Set(nearest.shown.slice(0, 1).map(r => r.facility_id)), [nearest])

  // Measured because the controls wrap differently by width and state; popups and map fits stay below them.
  const controlsRef = useRef<HTMLDivElement>(null)
  const [controlsBottom, setControlsBottom] = useState(0)
  // Runs after every render on purpose; it only sets state when the height changed, so it cannot loop.
  /* eslint-disable react-hooks/exhaustive-deps */
  useLayoutEffect(() => {
    const el = controlsRef.current
    const bottom = el ? el.offsetTop + el.offsetHeight : 0
    if (bottom !== controlsBottom) setControlsBottom(bottom)
  })
  /* eslint-enable react-hooks/exhaustive-deps */
  const popupPadding = useMemo(
    () => ({ top: controlsBottom + POPUP_GAP, bottom: bottomInset + POPUP_GAP }),
    [controlsBottom, bottomInset],
  )

  // Keyed by the shown IDs so the mobile list is only notified when the nearest set actually changes.
  const nearestPlaceKey = !nearestOn ? 'off' : resultsPending ? 'pending' : `on:${nearest.shown.map(r => r.facility_id).join(',')}`
  useEffect(() => {
    // While a new search loads, the list keeps its last places instead of flashing every facility.
    if (nearestPlaceKey === 'pending') return
    onNearestPlaces?.(nearestPlaceKey === 'off' ? null : nearest.shown.map(r => r.facility_id))
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [onNearestPlaces, nearestPlaceKey])

  const counts = {
    all: facilities.length,
    hospital: facilities.filter(f => f.category === "hospital").length,
    ambulatory: facilities.filter(f => f.category === "ambulatory").length,
    residential: facilities.filter(f => f.category === "residential").length,
  }
  const showLimitNote = isLookupPin && !nearestOn && !proximityLoading && limitReached && proximity === LOOKUP_PROXIMITY

  const highlighted = useMemo(
    () => facilities.find(f => f.id != null && f.id === activeHighlight?.id) ?? null,
    [facilities, activeHighlight?.id],
  )

  const displayedFacilities = useMemo(() => {
    if (nearestOn) {
      // Only the nearest few are drawn, in distance order; nothing while the nearby request is loading.
      if (proximityLoading) return []
      const byId = new Map(facilities.filter(f => f.id != null).map(f => [f.id as string, f]))
      return nearest.shown.flatMap(r => byId.get(r.facility_id) ?? [])
    }
    // When proximity results have loaded, they are already category-filtered by the DB.
    // When proximity is not active, apply category filter here on the full list.
    const emptyLookupAnswer = isLookupPin && proximityError === null
    const proximityActive = proximity !== 'all' && !proximityLoading && (proximityResults.length > 0 || emptyLookupAnswer)

    const list = proximityActive
      ? facilities.filter(f => f.id != null && distanceMap.has(f.id))
      : facilities.filter(f => categoryFilter === 'all' || f.category === categoryFilter)

    return list.filter(passesSubFilters)
  // passesSubFilters reads exactly the filter values listed here
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [facilities, proximity, proximityLoading, proximityResults, distanceMap, categoryFilter, openNow, open24h, openWeekends, waitTime, nearestOn, nearest, isLookupPin, proximityError])

  // Counts what is drawn. Without nearby results the full list is drawn, which is not a lookup result.
  useLookupShown(
    lookupAnchor,
    isLookupPin,
    proximityLoading || facilitiesLoading,
    proximityResults.length > 0 ? displayedFacilities.length : 0,
  )

  return (
    <div className="relative h-full w-full isolate">
      <MapContainer center={lookupAnchor ? [lookupAnchor.lat, lookupAnchor.lng] : cnTowerPos} zoom={12} scrollWheelZoom={false} zoomControl={!isMobile} className="h-full w-full z-0">
        <MapProvider activeTriage={activeTriage} recommendedId={recommendedId} isMobile={isMobile}>
          <TileLayer
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> &copy; <a href="https://carto.com/attributions">CARTO</a> | Powered by <a href="https://www.geoapify.com/">Geoapify</a>'
            url={cartoTileUrl('rastertiles/voyager')}
            tileSize={512}
            zoomOffset={-1}
            detectRetina={true}
          />
          <MapFitBounds keepView={view.center !== null} />
          <MapViewCommands center={view.center} zoom={view.zoom} />
          <MapSizeGuard sizeVersion={sizeVersion} />
          <MapClickHandler onMapClick={handleMapClick} />
          <ProximityAnchorView anchor={anchor} proximity={proximity} suspended={nearestOn} blocked={activeTriage.active} />
          {nearestOn && !resultsPending && (
            <NearestFit
              anchor={anchor}
              facilities={displayedFacilities}
              nearestLimit={nearestLimit}
              fitKey={`${anchor.lat},${anchor.lng}:${categoryFilter}:${nearest.shown.map(r => r.facility_id).join(',')}`}
              topCovered={controlsBottom}
              bottomCovered={bottomInset + (showLegend ? (isMobile ? LEGEND_HEIGHT_VERTICAL : LEGEND_HEIGHT_ROW) : 0)}
            />
          )}
          {manualPin && isLookupPin && (
            <LookupPin lat={manualPin.lat} lng={manualPin.lng} label={lookupLabel} />
          )}
          {manualPin && !isLookupPin && (
            <Marker position={[manualPin.lat, manualPin.lng]} icon={manualPinIcon} title="Search anchor" alt="Search anchor">
              <Tooltip
                direction="top"
                permanent={false}
                className="proximity-pin-tooltip"
              >
                <span style={{ fontSize: 11, fontWeight: 700, color: '#F97316' }}>⊕ Search anchor</span>
                <br />
                <span style={{ fontSize: 10, color: '#6B7280', fontFamily: 'monospace' }}>
                  {manualPin.lat.toFixed(4)}, {manualPin.lng.toFixed(4)}
                </span>
              </Tooltip>
              <Popup>
                <div style={{ textAlign: 'center', padding: '4px 0' }}>
                  <p style={{ fontSize: 12, fontWeight: 600, margin: '0 0 6px', color: '#3D3A35' }}>
                    Search from here
                  </p>
                  <button
                    onClick={clearPin}
                    style={{
                      fontSize: 11,
                      padding: '3px 10px',
                      borderRadius: 4,
                      border: '1px solid #F97316',
                      background: 'transparent',
                      color: '#F97316',
                      cursor: 'pointer',
                    }}
                  >
                    Remove pin
                  </button>
                </div>
              </Popup>
            </Marker>
          )}
          <Marker position={cnTowerPos} icon={cnTowerIcon}>
            <Tooltip className="text-[13px] font-semibold" direction="top">CN Tower Area</Tooltip>
          </Marker>
          <RoadRouteLayer />
          <HighlightedFacility request={activeHighlight} facility={highlighted} />
          <FacilityMarkerLayer
            displayedFacilities={displayedFacilities}
            triageCandidates={triageCandidates}
            pinnedIdRef={pinnedIdRef}
            distanceMap={distanceMap}
            openIds={nearestOn ? nearestIds : undefined}
            popupPadding={popupPadding}
            highlightedIds={highlightedSet}
            focusedId={view.selectedFacilityId}
          />
          {/* User Location marker */}
          {(activeTriage.userCoords || geo.coords) && (
            <Marker position={[activeTriage.userCoords?.lat ?? geo.coords!.lat, activeTriage.userCoords?.lng ?? geo.coords!.lng]} icon={userIcon}>
              <Tooltip className="text-[13px] font-semibold" direction="top">Your Location</Tooltip>
            </Marker>
          )}
          {/* Focus User Location button */}
          <FocusUserButton geo={geo} isMobile={isMobile} bottomInset={bottomInset} />
        </MapProvider>
      </MapContainer>

      {/* Travel mode selector when triage is active */}
      {!isMobile && activeTriage.active && (
        <div style={{
          position: 'absolute',
          top: 12,
          left: 54,
          zIndex: 20,
          background: 'rgba(10, 29, 39, 0.8)',
          backdropFilter: 'blur(12px)',
          border: '1px solid rgba(28, 70, 89, 0.6)',
          borderRadius: 10,
          padding: '3px',
          display: 'flex',
          gap: 3,
          pointerEvents: 'auto'
        }}>
          {(['car', 'bike', 'bus', 'walk'] as const).filter(mode => config.modes_enabled.includes(mode)).map(mode => {
            const isActive = travelMode === mode
            const icons = { car: 'ti ti-car', bike: 'ti ti-bike', bus: 'ti ti-bus', walk: 'ti ti-walk' }
            const labels = { car: 'Drive', bike: 'Cycle', bus: 'Transit', walk: 'Walk' }
            return (
              <button
                key={mode}
                type="button"
                data-testid={`mode-${mode}`}
                aria-pressed={isActive}
                aria-busy={isActive && routeLoading}
                disabled={routeLoading}
                onClick={() => onModeChange?.(mode)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 5,
                  padding: '5px 12px',
                  borderRadius: 7,
                  border: 'none',
                  background: isActive ? '#48F6C1' : 'transparent',
                  color: isActive ? '#061219' : '#A0B8C4',
                  fontSize: 11,
                  fontWeight: 600,
                  cursor: routeLoading ? 'progress' : 'pointer',
                  opacity: routeLoading && !isActive ? 0.5 : 1,
                  transition: 'all 0.2s',
                }}
                onMouseEnter={e => {
                  if (!isActive) {
                    ; (e.currentTarget as HTMLElement).style.background = 'rgba(72,246,193,0.08)'
                      ; (e.currentTarget as HTMLElement).style.color = '#E2F1F5'
                  }
                }}
                onMouseLeave={e => {
                  if (!isActive) {
                    ; (e.currentTarget as HTMLElement).style.background = 'transparent'
                      ; (e.currentTarget as HTMLElement).style.color = '#A0B8C4'
                  }
                }}
              >
                <i className={icons[mode]} style={{ fontSize: 13 }} />
                <span>{labels[mode]}</span>
              </button>
            )
          })}
        </div>
      )}

      {/* Filter chips — top-left, hidden when triage is active */}
      {!activeTriage.active && (
        <div ref={controlsRef} style={{
          position: 'absolute',
          top: 12,
          left: isMobile ? 12 : 54,
          right: isMobile ? 12 : 'auto',
          zIndex: 20,
          display: 'flex',
          flexDirection: 'column',
          gap: 8,
          pointerEvents: 'auto',
        }}>
          {/* Category Filter Chips */}
          <div style={{
            display: 'flex',
            gap: 6,
            overflowX: isMobile ? 'auto' : 'visible',
            whiteSpace: 'nowrap',
            paddingBottom: isMobile ? '4px' : 0,
            scrollbarWidth: 'none',
          }}>
            {FILTER_OPTIONS.map(opt => {
              const active = categoryFilter === opt.value
              // In a lookup visit only the selected chip shows the drawn count (hidden while loading); other chips keep label only.
              const chipCount = isLookupVisit
                ? (active && !resultsPending ? displayedFacilities.length : null)
                : (opt.value === 'all' ? counts.all : counts[opt.value])
              return (
                <button
                  key={opt.value}
                  onClick={() => setCategoryFilter(opt.value)}
                  style={{
                    padding: '5px 12px',
                    borderRadius: 999,
                    fontSize: 11,
                    fontWeight: 700,
                    letterSpacing: '0.02em',
                    border: `1px solid ${active ? opt.color : 'rgba(28,70,89,0.5)'}`,
                    background: active ? `${opt.color}22` : 'rgba(6,18,25,0.82)',
                    color: active ? opt.color : '#7AA0B0',
                    cursor: 'pointer',
                    backdropFilter: 'blur(12px)',
                    WebkitBackdropFilter: 'blur(12px)',
                    whiteSpace: 'nowrap',
                    transition: 'all 0.15s ease',
                  }}
                >
                  {chipCount !== null ? `${CHIP_LABEL[opt.value]} (${chipCount})` : CHIP_LABEL[opt.value]}
                </button>
              )
            })}
          </div>

          {nearestOn && !resultsPending && (
            <NearestSummary
              shownCount={nearest.shown.length}
              radiusM={nearest.radiusM}
              categoryLabel={CHIP_LABEL[categoryFilter]}
              nextLimit={nextNearestLimit(nearestLimit)}
              limitReached={limitReached}
              filteredOut={proximityResults.length > 0}
              onShowMore={handleShowMore}
            />
          )}

          {showLimitNote && (
            <div style={{
              display: 'flex',
              alignItems: 'center',
              padding: '6px 12px',
              borderRadius: 999,
              background: 'rgba(10, 29, 39, 0.82)',
              backdropFilter: 'blur(16px)',
              WebkitBackdropFilter: 'blur(16px)',
              border: '1px solid rgba(28, 70, 89, 0.55)',
              color: '#7AA0B0',
              fontSize: 11,
              fontWeight: 600,
              width: 'fit-content',
            }}>
              {`${NEARBY_LIMIT} nearest within ${LOOKUP_PROXIMITY}`}
            </div>
          )}

          {/* Static/Interactive Sub-filters */}
          <div style={{
            display: 'flex',
            gap: 6,
            alignItems: 'center',
            overflowX: isMobile ? 'auto' : 'visible',
            whiteSpace: 'nowrap',
            scrollbarWidth: 'none',
          }}>
            {/* Open Now toggle */}
            <button
              onClick={() => setOpenNow(!openNow)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 12px',
                borderRadius: 999,
                fontSize: 11,
                fontWeight: 700,
                letterSpacing: '0.02em',
                border: `1px solid ${openNow ? '#48F6C1' : 'rgba(28,70,89,0.5)'}`,
                background: openNow ? 'rgba(72,246,193,0.15)' : 'rgba(6,18,25,0.82)',
                color: openNow ? '#48F6C1' : '#7AA0B0',
                cursor: 'pointer',
                backdropFilter: 'blur(12px)',
                WebkitBackdropFilter: 'blur(12px)',
                transition: 'all 0.15s ease',
              }}
            >
              <i className="ti ti-clock" style={{ fontSize: 12 }} />
              Open Now
            </button>

            {/* Open 24/7 toggle */}
            <button
              onClick={() => setOpen24h(!open24h)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 12px',
                borderRadius: 999,
                fontSize: 11,
                fontWeight: 700,
                letterSpacing: '0.02em',
                border: `1px solid ${open24h ? '#48F6C1' : 'rgba(28,70,89,0.5)'}`,
                background: open24h ? 'rgba(72,246,193,0.15)' : 'rgba(6,18,25,0.82)',
                color: open24h ? '#48F6C1' : '#7AA0B0',
                cursor: 'pointer',
                backdropFilter: 'blur(12px)',
                WebkitBackdropFilter: 'blur(12px)',
                transition: 'all 0.15s ease',
              }}
            >
              <i className="ti ti-sun" style={{ fontSize: 12 }} />
              Open 24/7
            </button>

            {/* Open weekends toggle */}
            <button
              onClick={() => setOpenWeekends(!openWeekends)}
              style={{
                display: 'flex',
                alignItems: 'center',
                gap: 5,
                padding: '5px 12px',
                borderRadius: 999,
                fontSize: 11,
                fontWeight: 700,
                letterSpacing: '0.02em',
                border: `1px solid ${openWeekends ? '#48F6C1' : 'rgba(28,70,89,0.5)'}`,
                background: openWeekends ? 'rgba(72,246,193,0.15)' : 'rgba(6,18,25,0.82)',
                color: openWeekends ? '#48F6C1' : '#7AA0B0',
                cursor: 'pointer',
                backdropFilter: 'blur(12px)',
                WebkitBackdropFilter: 'blur(12px)',
                transition: 'all 0.15s ease',
              }}
            >
              <i className="ti ti-calendar-week" style={{ fontSize: 12 }} />
              Open weekends
            </button>

            {/* Wait Time Dropdown */}
            <div ref={waitRef} style={{ position: 'relative' }}>
              <button
                onClick={() => setWaitDropdownOpen(!waitDropdownOpen)}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: 5,
                  padding: '5px 12px',
                  borderRadius: 999,
                  fontSize: 11,
                  fontWeight: 700,
                  letterSpacing: '0.02em',
                  border: `1px solid ${waitTime !== 'all' ? '#48F6C1' : 'rgba(28,70,89,0.5)'}`,
                  background: waitTime !== 'all' ? 'rgba(72,246,193,0.15)' : 'rgba(6,18,25,0.82)',
                  color: waitTime !== 'all' ? '#48F6C1' : '#7AA0B0',
                  cursor: 'pointer',
                  backdropFilter: 'blur(12px)',
                  WebkitBackdropFilter: 'blur(12px)',
                  transition: 'all 0.15s ease',
                }}
              >
                <i className="ti ti-hourglass-high" style={{ fontSize: 12 }} />
                {waitTime === 'all' ? 'Wait Time: All' : `Wait: ${waitTime}`}
                <svg width="10" height="10" viewBox="0 0 12 12" fill="none" style={{ transform: waitDropdownOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s ease', display: 'inline-block', verticalAlign: 'middle', marginLeft: 2 }}>
                  <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                </svg>
              </button>

              {waitDropdownOpen && (
                <div style={{
                  position: 'absolute',
                  top: 'calc(100% + 6px)',
                  left: 0,
                  zIndex: 30,
                  background: 'rgba(6, 18, 25, 0.95)',
                  backdropFilter: 'blur(12px)',
                  WebkitBackdropFilter: 'blur(12px)',
                  border: '1px solid rgba(28, 70, 89, 0.6)',
                  borderRadius: 8,
                  padding: '4px 0',
                  minWidth: 140,
                  boxShadow: '0 8px 24px rgba(0,0,0,0.3)',
                }}>
                  {[
                    { value: 'all', label: 'All wait times' },
                    { value: '> 10 min', label: '> 10 min' },
                    { value: '> 25 min', label: '> 25 min' },
                    { value: '30 min+', label: '30 min+' },
                  ].map(opt => (
                    <button
                      key={opt.value}
                      onClick={() => {
                        setWaitTime(opt.value)
                        setWaitDropdownOpen(false)
                      }}
                      style={{
                        width: '100%',
                        padding: '7px 14px',
                        background: 'none',
                        border: 'none',
                        textAlign: 'left',
                        fontSize: 11,
                        fontWeight: 600,
                        color: waitTime === opt.value ? '#48F6C1' : '#A0B8C4',
                        cursor: 'pointer',
                        display: 'block',
                      }}
                      onMouseEnter={e => e.currentTarget.style.background = 'rgba(28, 70, 89, 0.3)'}
                      onMouseLeave={e => e.currentTarget.style.background = 'none'}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}
            </div>

            {/* Proximity Dropdown — hidden in the nearest view because the radius widens automatically */}
            {!nearestOn && (
              <div ref={proxRef} style={{ position: 'relative' }}>
                <button
                  onClick={() => setProxDropdownOpen(!proxDropdownOpen)}
                  data-testid="proximity-toggle"
                  style={{
                    display: 'flex',
                    alignItems: 'center',
                    gap: 5,
                    padding: '5px 12px',
                    borderRadius: 999,
                    fontSize: 11,
                    fontWeight: 700,
                    letterSpacing: '0.02em',
                    border: `1px solid ${proximity !== 'all' ? '#48F6C1' : 'rgba(28,70,89,0.5)'}`,
                    background: proximity !== 'all' ? 'rgba(72,246,193,0.15)' : 'rgba(6,18,25,0.82)',
                    color: proximity !== 'all' ? '#48F6C1' : '#7AA0B0',
                    cursor: 'pointer',
                    backdropFilter: 'blur(12px)',
                    WebkitBackdropFilter: 'blur(12px)',
                    transition: 'all 0.15s ease',
                  }}
                >
                  <i className="ti ti-map-pin" style={{ fontSize: 12 }} />
                  {proximityLoading
                    ? 'Searching…'
                    : proximity === 'all'
                      ? 'Proximity: All'
                      : `Dist: ${customRadiusKm !== null ? `${customRadiusKm} km` : proximity}`}
                  <svg width="10" height="10" viewBox="0 0 12 12" fill="none" style={{ transform: proxDropdownOpen ? 'rotate(180deg)' : 'none', transition: 'transform 0.15s ease', display: 'inline-block', verticalAlign: 'middle', marginLeft: 2 }}>
                    <path d="M2 4l4 4 4-4" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>

                {proxDropdownOpen && (
                  <div style={{
                    position: 'absolute',
                    top: 'calc(100% + 6px)',
                    left: 0,
                    zIndex: 30,
                    background: 'rgba(6, 18, 25, 0.95)',
                    backdropFilter: 'blur(12px)',
                    WebkitBackdropFilter: 'blur(12px)',
                    border: '1px solid rgba(28, 70, 89, 0.6)',
                    borderRadius: 8,
                    padding: '4px 0',
                    minWidth: 140,
                    boxShadow: '0 8px 24px rgba(0,0,0,0.3)',
                  }}>
                    {[
                      { value: 'all', label: 'All distances' },
                      ...PROXIMITY_OPTIONS,
                    ].map(opt => (
                      <button
                        key={opt.value}
                        onClick={() => {
                          patchView({ radius_km: radiusKmForOption(opt.value), nearestMode: false })
                          setProxDropdownOpen(false)
                        }}
                        style={{
                          width: '100%',
                          padding: '7px 14px',
                          background: 'none',
                          border: 'none',
                          textAlign: 'left',
                          fontSize: 11,
                          fontWeight: 600,
                          color: customRadiusKm === null && proximity === opt.value ? '#48F6C1' : '#A0B8C4',
                          cursor: 'pointer',
                          display: 'block',
                        }}
                        onMouseEnter={e => e.currentTarget.style.background = 'rgba(28, 70, 89, 0.3)'}
                        onMouseLeave={e => e.currentTarget.style.background = 'none'}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Loading indicator */}
      {facilitiesLoading && (
        <div style={{
          position: 'absolute', top: 52, left: 12, zIndex: 15,
          background: 'rgba(6, 18, 25, 0.85)',
          backdropFilter: 'blur(12px)',
          WebkitBackdropFilter: 'blur(12px)',
          border: '1px solid rgba(28, 70, 89, 0.6)',
          borderRadius: 8, padding: '6px 10px', fontSize: 12, color: '#7AA0B0',
          display: 'flex', alignItems: 'center', gap: 6,
        }}>
          <span style={{ width: 12, height: 12, borderRadius: '50%', border: '2px solid #48F6C1', borderTopColor: 'transparent', display: 'inline-block', animation: 'spin 0.8s linear infinite' }} />
          Loading facilities…
        </div>
      )}

      {/* Top-right: clear + facilities badge */}
      <div style={{ position: 'absolute', top: 12, right: 12, zIndex: 20, display: 'flex', alignItems: 'center', gap: 8, pointerEvents: 'auto' }}>
        {onClear && activeTriage.active && (
          <button
            onClick={onClear}
            aria-label="New conversation"
            style={{
              display: 'flex', alignItems: 'center', gap: 6,
              padding: '5px 12px', minHeight: 44,
              fontSize: 12, fontWeight: 700,
              background: 'rgba(255, 123, 147, 0.15)',
              border: '1px solid rgba(255, 123, 147, 0.50)',
              borderRadius: 999,
              color: '#FF7B93',
              cursor: 'pointer',
              backdropFilter: 'blur(12px)',
              WebkitBackdropFilter: 'blur(12px)',
              transition: 'all 0.15s ease',
            }}
            onMouseEnter={e => {
              ; (e.currentTarget as HTMLElement).style.background = 'rgba(255, 123, 147, 0.28)'
                ; (e.currentTarget as HTMLElement).style.borderColor = 'rgba(255, 123, 147, 0.80)'
            }}
            onMouseLeave={e => {
              ; (e.currentTarget as HTMLElement).style.background = 'rgba(255, 123, 147, 0.15)'
                ; (e.currentTarget as HTMLElement).style.borderColor = 'rgba(255, 123, 147, 0.50)'
            }}
          >
            <svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <path d="M18 6L6 18M6 6l12 12" />
            </svg>
            New conversation
          </button>
        )}
        {!isMobile && (
          <div style={{
            background: 'rgba(6, 18, 25, 0.85)',
            backdropFilter: 'blur(12px)',
            WebkitBackdropFilter: 'blur(12px)',
            border: '1px solid rgba(28, 70, 89, 0.6)',
            borderRadius: 999,
            padding: '6px 14px',
            fontSize: 11, fontWeight: 700,
            color: '#7AA0B0',
            display: 'flex', alignItems: 'center', gap: 8,
            pointerEvents: 'none',
          }}>
            <span style={{ position: 'relative', display: 'inline-flex', width: 8, height: 8 }}>
              <span
                className="animate-ping absolute inline-flex h-full w-full rounded-full"
                style={{ background: '#48F6C1', opacity: 0.75 }}
              />
              <span style={{ position: 'relative', width: 8, height: 8, borderRadius: '50%', background: '#48F6C1' }} />
            </span>
            {activeTriage.active
              ? `${triageCandidates.length} FACILITIES SHOWN`
              : isLookupVisit && resultsPending
                ? '— FACILITIES'
              : isLookupVisit || categoryFilter !== 'all' || openNow || open24h || openWeekends || waitTime !== 'all' || view.radius_km !== null
                ? `${displayedFacilities.length} OF ${facilities.length} SHOWN`
                : `${facilitiesLoading ? '—' : facilities.length} FACILITIES ACTIVE`
            }
          </div>
        )}
      </div>

      {showLegend && <FacilityLegend verticalLegend={verticalLegend} bottomInset={bottomInset} />}
    </div>
  )
})

function MapClickHandler({ onMapClick }: { onMapClick: (lat: number, lng: number) => void }) {
  useMapEvents({
    click: (e) => onMapClick(e.latlng.lat, e.latlng.lng),
  })
  return null
}

function ProximityAnchorView({
  anchor,
  proximity,
  suspended,
  blocked,
}: {
  anchor:    { lat: number; lng: number; source: string }
  proximity: string
  /** True while the nearest view fits the map itself. Turning it off re-centres on the radius. */
  suspended: boolean
  /** True while a triage result fits the map. Not an effect trigger: clearing a result must not move the map. */
  blocked: boolean
}) {
  const map = useMap()

  useEffect(() => {
    if (proximity === 'all' || suspended || blocked) return
    // Zoom level: 13 for tight radius (10km), 11 for wide (25/50km)
    const zoom = proximity === '10 km' ? 13 : 11
    map.setView([anchor.lat, anchor.lng], zoom, { animate: true, duration: 0.8 })
  // Re-center whenever anchor coords OR the selected radius changes.
  // anchor.source is intentionally NOT in the deps: we only re-center
  // when the user actively changes radius or moves the anchor point.
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [anchor.lat, anchor.lng, proximity, suspended])

  return null
}

const POPUP_GAP = 10
// Room a popup needs above its marker and to each side, and the legend's height, all in pixels.
const POPUP_HEIGHT = 220
const POPUP_HALF_WIDTH = 170
const LEGEND_HEIGHT_VERTICAL = 150
const LEGEND_HEIGHT_ROW = 80
/** The smallest band the fit may squeeze the places into, so the padding never exceeds the map. */
const FIT_MIN_BAND = 80
const FIT_MAX_ZOOM = 16

/** Fit padding that keeps places clear of the controls, legend and edges, with room for a popup above them. */
function fitPadding(size: { x: number; y: number }, topCovered: number, bottomCovered: number) {
  const bottom = Math.min(bottomCovered + POPUP_GAP, size.y / 2)
  const top = Math.max(0, Math.min(topCovered + POPUP_HEIGHT, size.y - bottom - FIT_MIN_BAND))
  const side = Math.max(0, Math.min(POPUP_HALF_WIDTH, (size.x - FIT_MIN_BAND) / 2))
  return {
    paddingTopLeft: [side, top] as L.PointTuple,
    paddingBottomRight: [side, bottom] as L.PointTuple,
  }
}

function NearestFit({ anchor, facilities, nearestLimit, fitKey, topCovered, bottomCovered }: {
  anchor: { lat: number; lng: number }
  facilities: Facility[]
  /** Current granular limit (3, 5, 10): 3 may zoom in to the places; 5 and 10 only keep or widen the view. */
  nearestLimit: number
  /** Changes when the anchor or the shown places change; the map refits then and not on unrelated re-renders. */
  fitKey: string
  topCovered: number
  bottomCovered: number
}) {
  const map = useMap()
  const facilitiesRef = useRef(facilities)
  facilitiesRef.current = facilities

  useEffect(() => {
    const points: L.LatLngTuple[] = [[anchor.lat, anchor.lng], ...facilitiesRef.current.map((f): L.LatLngTuple => [f.lat, f.lng])]
    // Always refit with padding: a place inside the map bounds can still sit under the controls or the legend.
    map.fitBounds(L.latLngBounds(points), {
      ...fitPadding(map.getSize(), topCovered, bottomCovered),
      maxZoom: nearestLimit === NEAREST_LIMIT ? FIT_MAX_ZOOM : map.getZoom(),
      animate: true,
    })
  }, [map, anchor.lat, anchor.lng, fitKey, nearestLimit, topCovered, bottomCovered])

  return null
}

const RING_VISIBLE_MS = 4000 // how long the ring stays once the map has arrived
const MOVEEND_FALLBACK_MS = 1200 // the map may already be there, so no moveend fires

// One ring and one flyTo per request; the 300 facility markers are not touched. The effect depends on
// the request only, so a facilities reload (a new facility object) never moves the map. The fade timer
// is local state, so MapPanel does not re-render when the ring disappears.
function HighlightedFacility({ request, facility }: {
  request: HighlightRequest | null
  facility: { lat: number; lng: number } | null
}) {
  const map = useMap()
  const [ringVisible, setRingVisible] = useState(false)
  const facilityRef = useRef(facility)
  facilityRef.current = facility

  useEffect(() => {
    const target = facilityRef.current
    if (!request || !target) { setRingVisible(false); return }

    setRingVisible(true)
    let timer: ReturnType<typeof setTimeout> | undefined
    const startFade = () => {
      map.off('moveend', startFade)
      clearTimeout(timer)
      timer = setTimeout(() => setRingVisible(false), RING_VISIBLE_MS)
    }
    map.once('moveend', startFade)
    timer = setTimeout(startFade, MOVEEND_FALLBACK_MS)

    const zoom = Math.max(map.getZoom(), 15)
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduceMotion) map.setView([target.lat, target.lng], zoom, { animate: false })
    else map.flyTo([target.lat, target.lng], zoom, { duration: 0.8 })

    return () => { map.off('moveend', startFade); clearTimeout(timer) }
  }, [map, request])

  if (!ringVisible || !facility) return null
  return <CircleMarker center={[facility.lat, facility.lng]} radius={22} pathOptions={{ color: '#48F6C1', weight: 3, fillOpacity: 0.1 }} interactive={false} />
}

// Moves the map when the view's centre changes (a plan's center_view, a restored chat). Null leaves the map alone.
function MapViewCommands({ center, zoom }: { center: [number, number] | null; zoom: number | null }) {
  const map = useMap()
  const lat = center?.[0]
  const lng = center?.[1]
  useEffect(() => {
    if (lat === undefined || lng === undefined) return
    const target = zoom ?? map.getZoom()
    const reduceMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
    if (reduceMotion) map.setView([lat, lng], target, { animate: false })
    else map.flyTo([lat, lng], target, { duration: 0.8 })
  }, [map, lat, lng, zoom])
  return null
}

function FocusUserButton({
  geo,
  isMobile,
  bottomInset,
}: {
  geo: ReturnType<typeof useGeolocation>
  isMobile: boolean
  bottomInset: number
}) {
  const map = useMap()

  const handleFocus = async () => {
    const coords = await geo.requestOnce()
    if (coords) {
      map.setView([coords.lat, coords.lng], 15, { animate: true })
    }
  }

  return (
    <button
      onClick={handleFocus}
      title="Focus on my location"
      style={{
        position: 'absolute',
        bottom: isMobile ? 16 + bottomInset : 16,
        right: 16,
        zIndex: 1000,
        width: 38,
        height: 38,
        borderRadius: '50%',
        background: 'rgba(6, 18, 25, 0.85)',
        backdropFilter: 'blur(12px)',
        WebkitBackdropFilter: 'blur(12px)',
        border: '1px solid rgba(28, 70, 89, 0.6)',
        color: '#48F6C1',
        display: 'flex',
        alignItems: 'center',
        justifyContent: 'center',
        cursor: 'pointer',
        boxShadow: '0 4px 12px rgba(0, 0, 0, 0.3)',
        transition: 'all 0.2s ease',
      }}
      onMouseEnter={e => {
        e.currentTarget.style.background = 'rgba(6, 18, 25, 0.95)'
        e.currentTarget.style.borderColor = '#48F6C1'
        e.currentTarget.style.transform = 'scale(1.05)'
      }}
      onMouseLeave={e => {
        e.currentTarget.style.background = 'rgba(6, 18, 25, 0.85)'
        e.currentTarget.style.borderColor = 'rgba(28, 70, 89, 0.6)'
        e.currentTarget.style.transform = 'scale(1)'
      }}
    >
      {geo.requesting ? (
        <span style={{
          width: 14,
          height: 14,
          borderRadius: '50%',
          border: '2px solid #48F6C1',
          borderTopColor: 'transparent',
          animation: 'spin 0.8s linear infinite',
          display: 'inline-block',
        }} />
      ) : (
        <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round">
          <circle cx="12" cy="12" r="10" />
          <circle cx="12" cy="12" r="3" fill="currentColor" />
          <line x1="12" y1="1" x2="12" y2="3" />
          <line x1="12" y1="21" x2="12" y2="23" />
          <line x1="1" y1="12" x2="3" y2="12" />
          <line x1="21" y1="12" x2="23" y2="12" />
        </svg>
      )}
    </button>
  )
}
