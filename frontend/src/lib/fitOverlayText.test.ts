import { describe, expect, it } from 'vitest'
import { fitOverlayText, splitAcrossBoxes } from './fitOverlayText'

// jsdom has no canvas, so widths use the 0.55em-per-character estimate.
describe('fitOverlayText', () => {
  it('keeps the PDF-matched size and box width when the string fits', () => {
    const fit = fitOverlayText('Hi', 80, 12, { fontSizePx: 11 })
    expect(fit.fontSize).toBe(11)
    expect(fit.width).toBe(80)
    expect(fit.scaleX).toBe(1)
  })

  it('never widens past the original box, so neighbouring words stay visible', () => {
    const fit = fitOverlayText('Booker, Chan and Savage', 100, 12, { fontSizePx: 11 })
    expect(fit.width).toBe(100)
  })

  it('shrinks a little before condensing', () => {
    const fit = fitOverlayText('Organization 1', 80, 12, { fontSizePx: 11 })
    expect(fit.fontSize).toBeLessThan(11)
    expect(fit.fontSize).toBeGreaterThanOrEqual(11 * 0.82)
    expect(fit.scaleX).toBe(1)
  })

  it('condenses horizontally when shrinking is not enough, keeping the full string', () => {
    const fit = fitOverlayText('Organization 12 Extra Long Alias Text', 40, 12, { fontSizePx: 11 })
    expect(fit.width).toBe(40)
    expect(fit.scaleX).toBeLessThan(1)
    expect(fit.scaleX).toBeGreaterThanOrEqual(0.45)
  })
})

describe('splitAcrossBoxes', () => {
  it('returns the whole text for a single box', () => {
    expect(splitAcrossBoxes('Sanders Group', [50], 11)).toEqual(['Sanders Group'])
  })

  it('fills each line of a wrapped span and drops no word', () => {
    const parts = splitAcrossBoxes('Booker, Chan and Savage', [40, 200], 11)
    expect(parts).toHaveLength(2)
    expect(parts.every((p) => p.length > 0)).toBe(true)
    expect(parts.join(' ')).toBe('Booker, Chan and Savage')
  })

  it('leaves no line blank when there are at least as many words as lines', () => {
    const parts = splitAcrossBoxes('Sanders Group', [500, 500], 11)
    expect(parts).toEqual(['Sanders', 'Group'])
  })
})
