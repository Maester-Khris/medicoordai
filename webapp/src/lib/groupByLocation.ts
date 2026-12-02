/** Places at identical coordinates (one building) would hide each other, so the map draws them as one marker. */
export function groupByLocation<T extends { lat: number; lng: number }>(places: T[]): T[][] {
  const groups = new Map<string, T[]>()
  for (const place of places) {
    const key = `${place.lat},${place.lng}`
    const group = groups.get(key)
    if (group) group.push(place)
    else groups.set(key, [place])
  }
  return [...groups.values()]
}
