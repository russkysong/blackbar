export const ZOOM_MIN = 0.4
export const ZOOM_MAX = 3
const ZOOM_STEP = 0.15

/** One zoom step, rounded so in-then-out lands back on exactly 100%. */
export function stepZoom(z: number, dir: 1 | -1): number {
  const next = Math.round((z + dir * ZOOM_STEP) * 100) / 100
  return Math.min(ZOOM_MAX, Math.max(ZOOM_MIN, next))
}
