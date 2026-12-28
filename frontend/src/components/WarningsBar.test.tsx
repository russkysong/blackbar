import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { WarningsBar } from './WarningsBar'
import { useStore } from '../state/store'

vi.mock('../state/store', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../state/store')>()
  return {
    ...actual,
    useStore: Object.assign(
      (selector: (state: import('../state/store').AppState) => unknown) => selector(actual.useStore.getState()),
      actual.useStore,
    ),
  }
})

afterEach(() => { vi.restoreAllMocks(); useStore.setState(useStore.getInitialState(), true) })

it('does not tell the user to run Detect after a known OCR timeout', () => {
  useStore.setState({
    meta: {
      id: 'abc',
      filename: 'scan.pdf',
      page_count: 1,
      page_sizes: [[612, 792]],
      sha256: '0'.repeat(64),
      scanned_pages: [{ page: 0, extractable_chars: 0, ocr_used: false, ocr_skip_reason: 'timeout' }],
      kind: 'pdf',
    },
    detection: {
      status: 'done',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).toContain('OCR timed out')
  expect(html).not.toContain('run Detect')
})

it('collapses a run of failed OCR pages into one warning', () => {
  useStore.setState({
    meta: {
      id: 'abc',
      filename: 'scan.pdf',
      page_count: 16,
      page_sizes: Array.from({ length: 16 }, () => [612, 792] as [number, number]),
      sha256: '0'.repeat(64),
      scanned_pages: Array.from({ length: 16 }, (_, page) => ({
        page,
        extractable_chars: 0,
        ocr_used: false,
        ocr_skip_reason: 'low_quality',
      })),
      kind: 'pdf',
    },
    detection: {
      status: 'done',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html.match(/too low quality/g)).toHaveLength(1)
  expect(html).toContain('Pages 1–16')
  expect(html).not.toContain('Page 1 OCR')
})

it('still asks to run Detect when OCR has not been attempted', () => {
  useStore.setState({
    meta: {
      id: 'abc',
      filename: 'scan.pdf',
      page_count: 1,
      page_sizes: [[612, 792]],
      sha256: '0'.repeat(64),
      scanned_pages: [{ page: 0, extractable_chars: 0, ocr_used: false }],
      kind: 'pdf',
    },
    detection: {
      status: 'idle',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).toContain('run Detect')
})

it('keeps Go to enabled with zero proposals and scrollToPage targets the page', () => {
  useStore.setState({
    meta: {
      id: 'abc',
      filename: 'scan.pdf',
      page_count: 2,
      page_sizes: [[612, 792], [612, 792]],
      sha256: '0'.repeat(64),
      scanned_pages: [{ page: 0, extractable_chars: 0, ocr_used: false, ocr_skip_reason: 'timeout' }],
      kind: 'pdf',
    },
    detection: {
      status: 'done',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).toContain('Go to p.1')
  expect(html).toContain('Jump to page 1')
  expect(html).not.toContain('disabled')

  useStore.getState().scrollToPage(0)
  const target = useStore.getState().scrollTarget
  expect(target?.page).toBe(0)
  expect(target?.proposalId).toBeUndefined()
  expect(useStore.getState().selectedId).toBeNull()
})

it('names doubtful places once and does not repeat the OCR line', () => {
  useStore.setState({
    meta: {
      id: 'abc', filename: 'scan.pdf', page_count: 1, page_sizes: [[612, 792]], sha256: '0'.repeat(64), kind: 'pdf',
      scanned_pages: [{
        page: 0, extractable_chars: 0, ocr_used: true, unsure_boxes: [{ page: 0, x0: 10, y0: 10, x1: 60, y1: 24 }],
      }],
    },
    detection: {
      status: 'done', done_chunks: 0, total_chunks: 0, error: null,
      warnings: ['OCR indexed 1 scanned page(s) — review low-confidence proposals carefully; OCR can misread.'],
    },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).toContain('1 place on page 1 could not be read clearly')
  expect(html).toContain('Page 1 was read with OCR')
  expect(html).not.toContain('OCR indexed')
})

it('warns when the uploaded source had text hidden under boxes', () => {
  useStore.setState({
    meta: {
      id: 'abc', filename: 'covered.pdf', page_count: 1, page_sizes: [[612, 792]],
      sha256: '0'.repeat(64), kind: 'pdf', scanned_pages: [],
      source_had_covered_text: true,
    },
    detection: { status: 'done', done_chunks: 0, total_chunks: 0, warnings: [], error: null },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).toContain('text hidden under black or coloured boxes')
})

it('says nothing about covered text when the source was clean', () => {
  useStore.setState({
    meta: {
      id: 'abc', filename: 'clean.pdf', page_count: 1, page_sizes: [[612, 792]],
      sha256: '0'.repeat(64), kind: 'pdf', scanned_pages: [],
      source_had_covered_text: false,
    },
    detection: { status: 'done', done_chunks: 0, total_chunks: 0, warnings: [], error: null },
    proposals: [],
  })
  const html = renderToStaticMarkup(<WarningsBar />)
  expect(html).not.toContain('black or coloured boxes')
})
