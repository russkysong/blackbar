import { describe, expect, it } from 'vitest'
import { cssFontForPdfFont, styleForBox, textRunsFromPdfContent } from './pageTextStyle'

describe('cssFontForPdfFont', () => {
  it('maps Times and Batang to serif stacks', () => {
    expect(cssFontForPdfFont('TimesNewRomanPSMT')).toMatch(/Times/)
    expect(cssFontForPdfFont('ABCDEF+Batang')).toMatch(/Batang/)
  })

  it('maps Helvetica and Malgun to sans stacks', () => {
    expect(cssFontForPdfFont('Helvetica')).toMatch(/Helvetica/)
    expect(cssFontForPdfFont('MalgunGothic')).toMatch(/Malgun/)
  })
})

describe('textRunsFromPdfContent + styleForBox', () => {
  it('uses overlapping run font size in PDF points', () => {
    const runs = textRunsFromPdfContent(
      [
        {
          str: 'Philip',
          fontName: 'TimesNewRomanPSMT',
          width: 36,
          transform: [12, 0, 0, 12, 72, 700],
        },
      ],
      792,
    )
    expect(runs).toHaveLength(1)
    expect(runs[0].fontSizePt).toBeCloseTo(12, 5)
    const style = styleForBox({ x0: 70, y0: 78, x1: 110, y1: 94 }, runs)
    expect(style?.fontSizePt).toBeCloseTo(12, 5)
    expect(style?.fontFamily).toMatch(/Times/)
  })
})
