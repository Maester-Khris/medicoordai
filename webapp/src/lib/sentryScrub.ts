// lat and lng travel in page and request addresses (the lookup page, /facilities/nearby):
// a visitor's position, which must not reach error monitoring.
const COORDINATE = /((?:^|[?&#])(?:lat|lng)=)[^&#\s"']*/gi

export function scrubCoordinates<T>(value: T): T {
  if (typeof value === "string") return value.replace(COORDINATE, "$1[removed]") as T
  if (Array.isArray(value)) return value.map(item => scrubCoordinates(item)) as T
  if (value !== null && typeof value === "object" && Object.getPrototypeOf(value) === Object.prototype) {
    return Object.fromEntries(
      Object.entries(value).map(([key, item]) => [key, scrubCoordinates(item)]),
    ) as T
  }
  return value
}
