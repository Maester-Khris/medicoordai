import type { MapViewState } from '../../../shared/types'
import { NEAREST_LIMIT } from './nearestFirst'

/** The map as it opens: no filters, no highlight, nothing moved. */
export function defaultMapView(): MapViewState {
  return {
    categoryFilter: 'all', openNow: false, open24h: false, openWeekends: false, waitTime: 'all',
    radius_km: null, highlightedIds: [], nearestMode: false, nearestLimit: NEAREST_LIMIT,
    manualPin: null, selectedFacilityId: null, center: null, zoom: null,
  }
}
