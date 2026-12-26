import { describe, expect, it } from 'vitest'
import { ZOOM_MAX, ZOOM_MIN, stepZoom } from './zoom'

describe('stepZoom', () => {
  it('returns to exactly 100% after zooming in then out', () => {
    expect(stepZoom(stepZoom(1, 1), -1)).toBe(1)
    let z = 1
    for (let i = 0; i < 5; i++) z = stepZoom(z, 1)
    for (let i = 0; i < 5; i++) z = stepZoom(z, -1)
    expect(z).toBe(1)
  })

  it('stays inside the zoom limits', () => {
    expect(stepZoom(ZOOM_MIN, -1)).toBe(ZOOM_MIN)
    expect(stepZoom(ZOOM_MAX, 1)).toBe(ZOOM_MAX)
  })
})
