import type { DocumentMeta, Proposal, RedactionBox } from '../types'

type Rect = [x0: number, y0: number, x1: number, y1: number]

/** Whether the boxes together cover the place, give or take its 2 pt margin (mirrors unsure_note in service.py). */
function covered(place: RedactionBox, boxes: RedactionBox[]): boolean {
  let left: Rect[] = [[place.x0 + 2, place.y0 + 2, place.x1 - 2, place.y1 - 2]]
  for (const b of boxes) {
    if (b.page !== place.page) continue
    left = left.flatMap(([x0, y0, x1, y1]): Rect[] => {
      const [hx0, hy0, hx1, hy1] = [Math.max(x0, b.x0), Math.max(y0, b.y0), Math.min(x1, b.x1), Math.min(y1, b.y1)]
      if (hx0 >= hx1 || hy0 >= hy1) return [[x0, y0, x1, y1]]
      const rest: Rect[] = [[x0, y0, x1, hy0], [x0, hy1, x1, y1], [x0, hy0, hx0, hy1], [hx1, hy0, x1, hy1]]
      return rest.filter((r) => r[0] < r[2] && r[1] < r[3])
    })
  }
  return left.length === 0
}

/** Doubtful places on scanned pages that no accepted box covers yet. */
export function unsurePlaces(
  meta: DocumentMeta | null, proposals: Proposal[], page?: number,
): RedactionBox[] {
  const places = (meta?.scanned_pages ?? [])
    .filter((s) => page === undefined || s.page === page)
    .flatMap((s) => s.unsure_boxes ?? [])
  if (places.length === 0) return places
  const accepted = proposals.filter((p) => p.status === 'accepted').flatMap((p) => p.boxes)
  return places.filter((place) => !covered(place, accepted))
}

export function unsureMessage(places: RedactionBox[]): string {
  const pages = [...new Set(places.map((b) => b.page + 1))]
  const count = places.length === 1 ? '1 place' : `${places.length} places`
  const where = pages.length === 1 ? `page ${pages[0]}` : `pages ${pages.join(', ')}`
  return `${count} on ${where} could not be read clearly. Names there may have been missed: `
    + 'check the dashed outlines by eye and draw a box over anything private.'
}
