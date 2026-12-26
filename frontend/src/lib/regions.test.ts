import { afterEach, describe, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import { useStore } from '../state/store'
import type { DocumentMeta, ImageRegion, Proposal } from '../types'
import { canReject, hasImageContent, isImageContent, pageRegionFor, regionFor, regionTitle } from './regions'

afterEach(() => vi.restoreAllMocks())

const meta = (ocrPages: number[] = []): DocumentMeta => ({
  id: 'd', filename: 'x.pdf', page_count: 3, page_sizes: [[595, 842], [595, 842], [595, 842]], sha256: '',
  kind: 'pdf', scanned_pages: ocrPages.map((page) => ({ page, extractable_chars: 0, ocr_used: true })),
})

const box = (page: number, x0 = 100, y0 = 200, x1 = 500, y1 = 500) => ({ page, x0, y0, x1, y1 })

function prop(over: Partial<Proposal>): Proposal {
  return { id: 'p', span: null, boxes: [box(0)], status: 'accepted', replacement: null, ...over }
}

const image: ImageRegion = { index: 0, page: 1, x0: 100, y0: 200, x1: 500, y1: 500 }

describe('keeping a picture export stopped on', () => {
  it('rejects an open region but removes one the user added', () => {
    expect(canReject(prop({ scope: 'image', status: 'proposed' }))).toBe(true)
    expect(canReject(prop({ scope: 'image', status: 'accepted' }))).toBe(false)
    expect(canReject(prop({}))).toBe(false)
  })
})

describe('image content rule', () => {
  it('treats whole regions, OCR text and scanned pages as pixels', () => {
    expect(isImageContent(prop({ scope: 'page' }), meta())).toBe(true)
    expect(isImageContent(prop({ boxes: [box(2)] }), meta([2]))).toBe(true)
    expect(isImageContent(prop({
      span: { start: 0, end: 3, text: 'Ann', category: 'person', confidence: 1, sources: ['ocr'], sensitivity: 'medium' },
    }), meta())).toBe(true)
    expect(isImageContent(prop({ boxes: [box(0)] }), meta([2]))).toBe(false)
  })

  it('knows when the Label note applies', () => {
    expect(hasImageContent(meta(), 0, [])).toBe(false)
    expect(hasImageContent(meta(), 1, [])).toBe(true)
    expect(hasImageContent(meta([0]), 0, [])).toBe(true)
  })
})

describe('region lookups', () => {
  it('matches a picture to its accepted whole-image redaction', () => {
    const region = prop({ scope: 'image', boxes: [box(1)] })
    expect(regionFor(image, [region])).toBe(region)
    expect(regionFor(image, [{ ...region, status: 'rejected' }])).toBeUndefined()
    expect(regionFor({ index: 0, part: 'word/media/image1.png' }, [prop({ scope: 'image', boxes: [], part: 'word/media/image1.png' })])).toBeDefined()
  })

  it('finds a whole-page redaction and names regions plainly', () => {
    const page = prop({ scope: 'page', boxes: [box(2, 0, 0, 595, 842)] })
    expect(pageRegionFor(2, [page])).toBe(page)
    expect(pageRegionFor(1, [page])).toBeUndefined()
    expect(regionTitle(page)).toBe('Whole page 3')
    expect(regionTitle(prop({ scope: 'image', boxes: [], part: 'word/media/image1.png' }))).toBe('Whole picture · image1.png')
    expect(regionTitle(prop({ boxes: [] }))).toBe('manual box')
  })
})

describe('addRegion', () => {
  it('adds the server proposal once, selects it and refreshes labels', async () => {
    const created = prop({ id: 'r1', scope: 'page', boxes: [box(0, 0, 0, 595, 842)] })
    const add = vi.spyOn(api, 'addRegion').mockResolvedValue(created)
    const labels = vi.spyOn(api, 'styleLabels').mockResolvedValue({ mode: 'label', labels: { r1: 'Page redacted' } })
    useStore.setState({ docId: 'd', meta: meta(), proposals: [], exportMode: 'label', styleLabels: {} })
    await useStore.getState().addRegion({ scope: 'page', page: 0 })
    await useStore.getState().addRegion({ scope: 'page', page: 0 })
    expect(add).toHaveBeenCalledWith('d', { scope: 'page', page: 0 })
    expect(useStore.getState().proposals.map((p) => p.id)).toEqual(['r1'])
    expect(useStore.getState().selectedId).toBe('r1')
    expect(labels).toHaveBeenCalled()
    expect(useStore.getState().styleLabels).toEqual({ r1: 'Page redacted' })
  })
})
