import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { TopBar } from './TopBar'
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

it('demotes Re-detect from primary after results exist (style lives on the viewer)', () => {
  useStore.setState({
    meta: {
      id: 'abc',
      filename: 'contract.pdf',
      page_count: 1,
      page_sizes: [[612, 792]],
      sha256: '0'.repeat(64),
      scanned_pages: [],
      kind: 'pdf',
    },
    config: { tools: { ocr: true, tesseract: true, libreoffice: true } },
    detection: {
      status: 'done',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    proposals: [{
      id: 'p1',
      status: 'accepted',
      boxes: [{ page: 0, x0: 0, y0: 0, x1: 10, y1: 10 }],
      span: {
        start: 0, end: 4, text: 'Acme', category: 'org',
        confidence: 0.9, sources: ['ner'], sensitivity: 'medium',
      },
      replacement: null,
    }],
  })
  const html = renderToStaticMarkup(<TopBar />)
  expect(html).toContain('Local only')
  expect(html).toContain('Re-detect')
  expect(html).not.toContain('Preview')
  const redetectIdx = html.indexOf('>Re-detect<')
  const beforeRe = html.slice(Math.max(0, redetectIdx - 80), redetectIdx)
  expect(beforeRe).not.toContain('primary')
})

it('marks exactly one current step, the one narrow layouts keep', () => {
  const meta = {
    id: 'abc', filename: 'contract.pdf', page_count: 1, page_sizes: [[612, 792]] as [number, number][],
    sha256: '0'.repeat(64), scanned_pages: [], kind: 'pdf' as const,
  }
  const currentStep = () => {
    const html = renderToStaticMarkup(<TopBar />)
    expect(html.match(/aria-current="step"/g)).toHaveLength(1)
    return /aria-current="step".*?flow-name">(\w+)</.exec(html)?.[1]
  }
  const proposal = (status: 'proposed' | 'accepted') => ({
    id: 'p1', status, boxes: [{ page: 0, x0: 0, y0: 0, x1: 10, y1: 10 }], span: null, replacement: null,
  })
  useStore.setState({ meta })
  expect(currentStep()).toBe('Detect')
  useStore.setState({ proposals: [proposal('proposed')] })
  expect(currentStep()).toBe('Review')
  useStore.setState({ proposals: [proposal('accepted')] })
  expect(currentStep()).toBe('Export')
})
