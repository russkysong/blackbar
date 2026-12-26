import { expect, it } from 'vitest'
import type { DocumentMeta, Proposal, RedactionBox } from '../types'
import { unsureMessage, unsurePlaces } from './unsure'

const box = (page: number, x0: number, x1: number): RedactionBox => ({ page, x0, y0: 10, x1, y1: 30 })
const meta = {
  scanned_pages: [
    { page: 0, extractable_chars: 0, ocr_used: true, unsure_boxes: [box(0, 100, 200)] },
    { page: 2, extractable_chars: 0, ocr_used: true, unsure_boxes: [box(2, 100, 200), box(2, 300, 400)] },
    { page: 3, extractable_chars: 0, ocr_used: true },
  ],
} as DocumentMeta
const change = (status: Proposal['status'], ...boxes: RedactionBox[]) =>
  ({ id: 'x', status, boxes, span: null }) as unknown as Proposal

it('lists doubtful places, on one page or all', () => {
  expect(unsurePlaces(meta, [])).toHaveLength(3)
  expect(unsurePlaces(meta, [], 2)).toHaveLength(2)
  expect(unsurePlaces(meta, [], 3)).toEqual([])
  expect(unsurePlaces(null, [])).toEqual([])
})

it('drops a place once accepted boxes cover it, also two side by side', () => {
  expect(unsurePlaces(meta, [change('accepted', box(0, 90, 150), box(0, 150, 210))], 0)).toEqual([])
  expect(unsurePlaces(meta, [change('accepted', box(0, 90, 150))], 0)).toHaveLength(1)
  expect(unsurePlaces(meta, [change('proposed', box(0, 90, 210))], 0)).toHaveLength(1)
  expect(unsurePlaces(meta, [change('accepted', box(1, 90, 210))], 0)).toHaveLength(1)
})

it('says how many and where', () => {
  expect(unsureMessage([box(0, 1, 2)])).toContain('1 place on page 1 ')
  expect(unsureMessage(unsurePlaces(meta, []))).toContain('3 places on pages 1, 3 ')
})
