import { describe, expect, it } from 'vitest'
import { boxToPixels, clampRect, dragToRect, pixelsToBox } from './coords'

describe('coordinate contract (PDF points, top-left origin, y-down)', () => {
  it('round-trips box -> pixels -> box at any scale', () => {
    const box = { page: 3, x0: 72.5, y0: 100.25, x1: 210.75, y1: 118.5 }
    for (const scale of [0.5, 1, 1.3333, 2.7]) {
      const px = boxToPixels(box, scale)
      const back = pixelsToBox(3, px, scale)
      expect(back.x0).toBeCloseTo(box.x0, 6)
      expect(back.y0).toBeCloseTo(box.y0, 6)
      expect(back.x1).toBeCloseTo(box.x1, 6)
      expect(back.y1).toBeCloseTo(box.y1, 6)
      expect(back.page).toBe(3)
    }
  })

  it('scales linearly: a point at (72, 72)pt lands at (144, 144)px at 2x', () => {
    const px = boxToPixels({ page: 0, x0: 72, y0: 72, x1: 144, y1: 144 }, 2)
    expect(px).toEqual({ left: 144, top: 144, width: 144, height: 144 })
  })
})

describe('dragToRect', () => {
  it('normalizes drags in every direction', () => {
    const expected = { left: 10, top: 20, width: 30, height: 40 }
    expect(dragToRect(10, 20, 40, 60)).toEqual(expected) // SE
    expect(dragToRect(40, 60, 10, 20)).toEqual(expected) // NW
    expect(dragToRect(40, 20, 10, 60)).toEqual(expected) // SW
    expect(dragToRect(10, 60, 40, 20)).toEqual(expected) // NE
  })
})

describe('clampRect', () => {
  it('clamps to page bounds', () => {
    const r = clampRect({ left: -10, top: 780, width: 700, height: 100 }, 612, 792)
    expect(r.left).toBe(0)
    expect(r.top).toBe(780)
    expect(r.width).toBeLessThanOrEqual(612)
    expect(r.top + r.height).toBeLessThanOrEqual(792)
  })
})
