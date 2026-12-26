import { afterEach, describe, expect, it, vi } from 'vitest'
import { ApiError, api } from '../api/client'
import type { ExportResponse, Proposal, Sensitivity } from '../types'
import {
  bulkAcceptable,
  estimateDetectSeconds,
  groupByCategory,
  reviewSequence,
  reviewCompleteness,
  reviewCounts,
  useStore,
} from './store'

afterEach(() => {
  vi.restoreAllMocks()
  vi.useRealTimers()
})

function proposal(
  id: string,
  category: string | null,
  status: Proposal['status'],
  sensitivity: Sensitivity = 'medium',
): Proposal {
  return {
    id,
    status,
    boxes: [{ page: 0, x0: 0, y0: 0, x1: 10, y1: 10 }],
    span: category
      ? { start: 0, end: 4, text: 'text', category: category as never, confidence: 1, sources: ['regex'], sensitivity }
      : null,
    replacement: null,
  }
}

describe('groupByCategory', () => {
  it('groups by span category with manual boxes in their own group', () => {
    const groups = groupByCategory([
      proposal('a', 'person', 'proposed'),
      proposal('b', 'person', 'accepted'),
      proposal('c', 'amount', 'proposed'),
      proposal('d', null, 'accepted'),
    ])
    expect([...groups.keys()]).toEqual(['person', 'amount', 'manual'])
    expect(groups.get('person')).toHaveLength(2)
    expect(groups.get('manual')).toHaveLength(1)
  })
})

describe('reviewCounts', () => {
  it('counts statuses', () => {
    const counts = reviewCounts([
      proposal('a', 'person', 'proposed'),
      proposal('b', 'person', 'accepted'),
      proposal('c', 'org', 'accepted'),
      proposal('d', 'org', 'rejected'),
    ])
    expect(counts).toEqual({ total: 4, accepted: 2, rejected: 1, pending: 1 })
  })
})

describe('reviewCompleteness', () => {
  it('is 0 with no proposals and 1 when none pending', () => {
    expect(reviewCompleteness([])).toBe(0)
    expect(
      reviewCompleteness([
        proposal('a', 'person', 'accepted'),
        proposal('b', 'org', 'rejected'),
      ]),
    ).toBe(1)
  })

  it('counts accepted+rejected over total', () => {
    expect(
      reviewCompleteness([
        proposal('a', 'person', 'proposed'),
        proposal('b', 'person', 'accepted'),
        proposal('c', 'org', 'accepted'),
        proposal('d', 'org', 'rejected'),
      ]),
    ).toBe(0.75)
  })
})

describe('estimateDetectSeconds', () => {
  it('scales with page count and has a floor', () => {
    expect(estimateDetectSeconds(1, 'standard')).toBeGreaterThanOrEqual(8)
    expect(estimateDetectSeconds(10, 'standard')).toBeGreaterThan(
      estimateDetectSeconds(1, 'standard'),
    )
  })

  it('estimates thorough longer than standard', () => {
    expect(estimateDetectSeconds(5, 'thorough')).toBeGreaterThan(
      estimateDetectSeconds(5, 'standard'),
    )
  })
})

describe('completed detection refresh', () => {
  it('refreshes OCR page metadata as well as proposals', async () => {
    vi.useFakeTimers()
    const before = {
      id: 'doc', filename: 'scan.pdf', page_count: 1,
      page_sizes: [[612, 792] as [number, number]], sha256: 'hash',
      scanned_pages: [{ page: 0, extractable_chars: 0, ocr_used: false }],
      kind: 'pdf' as const,
    }
    const after = {
      ...before,
      scanned_pages: [{ page: 0, extractable_chars: 0, ocr_used: true }],
    }
    const found = proposal('found', 'person', 'proposed')

    vi.spyOn(api, 'startDetection').mockResolvedValue({
      doc_id: 'doc', status: 'running', done_chunks: 0, total_chunks: 0,
      warnings: [], error: null, proposal_count: 0,
    })
    vi.spyOn(api, 'jobStatus').mockResolvedValue({
      doc_id: 'doc', status: 'done', done_chunks: 0, total_chunks: 0,
      warnings: [], error: null, proposal_count: 1,
    })
    vi.spyOn(api, 'getDocument').mockResolvedValue({
      meta: after,
      detection: { status: 'done', done_chunks: 0, total_chunks: 0, warnings: [], error: null },
      proposal_count: 1,
      exported: false,
    })
    vi.spyOn(api, 'proposals').mockResolvedValue({ proposals: [found] })
    const bulk = vi.spyOn(api, 'patchProposalsBulk').mockResolvedValue({
      proposals: [{ ...found, status: 'accepted' }],
    })

    useStore.setState({
      docId: 'doc', meta: before, proposals: [],
      detection: { status: 'idle', done_chunks: 0, total_chunks: 0, warnings: [], error: null },
    })
    await useStore.getState().startDetection('standard')
    await vi.advanceTimersByTimeAsync(750)
    await vi.runAllTimersAsync()

    expect(useStore.getState().meta?.scanned_pages[0].ocr_used).toBe(true)
    expect(useStore.getState().selectedId).toBe('found')
    expect(useStore.getState().scrollTarget?.proposalId).toBe('found')
    expect(bulk).toHaveBeenCalledWith('doc', ['found'], 'accepted')
    expect(useStore.getState().proposals[0]?.status).toBe('accepted')
  })
})

describe('bulkAcceptable', () => {
  it('excludes low/review-tier and non-pending spans from bulk-accept', () => {
    const accepted = bulkAcceptable([
      proposal('a', 'person', 'proposed', 'medium'),       // eligible
      proposal('b', 'date_operative', 'proposed', 'review'), // review-tier -> excluded
      proposal('c', 'ssn', 'proposed', 'high'),            // eligible (high still bulk-acceptable)
      proposal('d', 'person', 'accepted', 'medium'),       // not pending -> excluded
      proposal('e', 'org', 'proposed', 'low'),             // weak -> excluded
    ])
    expect(accepted.map((p) => p.id)).toEqual(['a', 'c'])
  })

  it('returns nothing when every pending span needs explicit review', () => {
    const accepted = bulkAcceptable([
      proposal('a', 'date_operative', 'proposed', 'review'),
      proposal('b', 'org', 'proposed', 'low'),
    ])
    expect(accepted).toEqual([])
  })
})

function at(id: string, page: number, x0: number, y0: number, confidence = 1, status: Proposal['status'] = 'proposed'): Proposal {
  return {
    id, status, replacement: null,
    boxes: [{ page, x0, y0, x1: x0 + 40, y1: y0 + 10 }],
    span: { start: 0, end: 1, text: id, category: 'person', confidence, sources: ['regex'], sensitivity: 'medium' },
  }
}

describe('reviewSequence', () => {
  it('walks a two-column page line by line across both columns', () => {
    // Left (KO) column at x=50, right (EN) at x=320. Right lines sit 1–2pt lower.
    const rows = reviewSequence([
      at('ko-1', 0, 50, 100), at('ko-2', 0, 50, 140), at('ko-3', 0, 50, 180),
      at('en-1', 0, 320, 101), at('en-2', 0, 320, 142), at('en-3', 0, 320, 181),
      at('next-page', 1, 50, 20),
    ], 'reading')
    expect(rows.map((d) => d.proposal.id)).toEqual(
      ['ko-1', 'en-1', 'ko-2', 'en-2', 'ko-3', 'en-3', 'next-page'],
    )
  })

  it('does not move a row when its status changes', () => {
    const before = [at('a', 0, 50, 100), at('b', 0, 50, 200, 1, 'proposed')]
    const after = [at('a', 0, 50, 100, 1, 'accepted'), at('b', 0, 50, 200)]
    expect(reviewSequence(before, 'reading').map((d) => d.proposal.id))
      .toEqual(reviewSequence(after, 'reading').map((d) => d.proposal.id))
  })

  it('confidence order puts the most certain first and keeps page order on ties', () => {
    const rows = reviewSequence([
      at('weak', 0, 50, 100, 0.6), at('sure-low', 0, 50, 300, 0.99),
      at('sure-high', 0, 50, 200, 0.99), at('mid', 0, 50, 50, 0.85),
    ], 'confidence')
    expect(rows.map((d) => d.proposal.id)).toEqual(['sure-high', 'sure-low', 'mid', 'weak'])
  })
})

describe('auto picks', () => {
  it('counts a kept and an undone auto pick once each, then forgets them', async () => {
    const a = at('a', 0, 0, 0, 1, 'accepted')
    const b = at('b', 0, 0, 50, 1, 'accepted')
    useStore.setState({
      docId: 'doc', proposals: [a, b], autoAccepted: ['a', 'b'], autoStats: { kept: 0, undone: 0 },
    })
    const patch = vi.spyOn(api, 'patchProposal').mockResolvedValue({ ...b, status: 'rejected' })
    await useStore.getState().setStatusForName('a', 'accepted')
    expect(patch).not.toHaveBeenCalled()
    await useStore.getState().setStatusForName('b', 'rejected')
    const s = useStore.getState()
    expect(s.autoAccepted).toEqual([])
    expect(s.autoStats).toEqual({ kept: 1, undone: 1 })
  })
})

describe('searchAndRedact', () => {
  it('accepts an existing suggestion in place instead of adding a duplicate row', async () => {
    const open = proposal('one', 'jurisdiction', 'proposed')
    const other = proposal('two', 'person', 'rejected')
    useStore.setState({ docId: 'doc', proposals: [open, other] })
    vi.spyOn(api, 'styleLabels').mockResolvedValue({ labels: {} } as never)
    vi.spyOn(api, 'redactText').mockResolvedValue({
      proposals: [{ ...open, status: 'accepted' }, proposal('new', 'other', 'accepted')],
      matched: 2,
    })
    const result = await useStore.getState().searchAndRedact('Russia')
    expect(result).toEqual({ changed: 2, matched: 2 })
    const rows = useStore.getState().proposals
    expect(rows.map((p) => p.id)).toEqual(['one', 'two', 'new'])
    expect(rows[0].status).toBe('accepted')
    expect(rows[1].status).toBe('rejected')
  })
})

describe('export invalidation', () => {
  const exported: ExportResponse = {
    extraction_safe: true, redacted_url: '/old.pdf', manifest_url: '/manifest.json',
    legend_url: null, censored_url: null,
  }

  it.each(['status', 'bulk', 'replacement', 'boxes', 'remove', 'add', 'search', 'mode'])(
    'clears downloads after %s changes', async (change) => {
      const p = proposal('one', 'person', 'accepted')
      useStore.setState({ docId: 'doc', proposals: [p], exportInfo: exported, exportMode: 'box', previewStale: false })
      vi.spyOn(api, 'patchProposal').mockResolvedValue(p)
      vi.spyOn(api, 'patchProposalsBulk').mockResolvedValue({ proposals: [p] })
      vi.spyOn(api, 'deleteProposal').mockResolvedValue({ deleted: p.id })
      vi.spyOn(api, 'addBox').mockResolvedValue({ ...p, id: 'two', span: null })
      vi.spyOn(api, 'redactText').mockResolvedValue({ proposals: [{ ...p, id: 'two' }], matched: 1 })
      const s = useStore.getState()
      switch (change) {
        case 'status': await s.setStatus(p.id, 'rejected'); break
        case 'bulk': await s.setStatusBulk([p.id], 'rejected'); break
        case 'replacement': await s.setReplacement(p.id, 'Other'); break
        case 'boxes': await s.updateBoxes(p.id, [{ ...p.boxes[0], x1: 20 }]); break
        case 'remove': await s.removeProposal(p.id); break
        case 'add': await s.addBox(p.boxes[0]); break
        case 'search': await s.searchAndRedact('Other'); break
        case 'mode': s.setExportMode('label'); break
      }
      expect(useStore.getState().exportInfo).toBeNull()
      expect(useStore.getState().previewStale).toBe(true)
    },
  )

  it('does not restore an export response after review changed in flight', async () => {
    let finish!: (result: ExportResponse) => void
    vi.spyOn(api, 'exportDocument').mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const p = proposal('one', 'person', 'accepted')
    vi.spyOn(api, 'patchProposal').mockResolvedValue(p)
    useStore.setState({ docId: 'doc', proposals: [p], exportInfo: null, exportMode: 'box' })
    const pending = useStore.getState().doExport()
    await useStore.getState().setStatus(p.id, 'rejected')
    finish(exported)
    await pending
    expect(useStore.getState().exportInfo).toBeNull()
  })

  it('waits for a review mutation before permitting export', async () => {
    let finish!: (result: Proposal) => void
    const p = proposal('one', 'person', 'accepted')
    vi.spyOn(api, 'patchProposal').mockImplementation(() => new Promise((resolve) => { finish = resolve }))
    const exportRequest = vi.spyOn(api, 'exportDocument').mockResolvedValue(exported)
    useStore.setState({ docId: 'doc', proposals: [p], exportInfo: null })
    const pending = useStore.getState().setStatus(p.id, 'rejected')
    await useStore.getState().doExport()
    expect(exportRequest).not.toHaveBeenCalled()
    finish(p)
    await pending
  })

  it('clears previous success when a re-export fails', async () => {
    vi.spyOn(api, 'exportDocument').mockRejectedValue(new Error('verification failed'))
    useStore.setState({ docId: 'doc', exportInfo: exported })
    await useStore.getState().doExport()
    expect(useStore.getState().exportInfo).toBeNull()
  })
})

describe('upload refusal', () => {
  afterEach(() => {
    useStore.setState(useStore.getInitialState(), true)
  })

  it('keeps upload view with no downloads, then accepts a supported file', async () => {
    useStore.setState(useStore.getInitialState(), true)
    vi.stubGlobal('window', { location: { hash: '' } })
    vi.spyOn(api, 'upload').mockRejectedValueOnce(
      new ApiError(422, 'No PDF proof backend succeeded. native: native proof omits 1 embedded visual(s); a layout engine is required for this file'),
    )
    await useStore.getState().uploadDocument(new File(['x'], 'notes-image.pptx'))
    const refused = useStore.getState()
    expect(refused.view).toBe('upload')
    expect(refused.docId).toBeNull()
    expect(refused.exportInfo).toBeNull()
    expect(refused.busy).toBeNull()
    expect(refused.error).toMatch(/pictures that the local PDF proof cannot keep/i)
    expect(refused.error).not.toMatch(/backend/i)
    expect(refused.error).not.toMatch(/native proof omits/i)

    vi.spyOn(api, 'upload').mockResolvedValueOnce({
      meta: {
        id: 'okdoc', filename: 'notes.pptx', page_count: 1,
        page_sizes: [[612, 792]], sha256: '0'.repeat(64), scanned_pages: [], kind: 'pptx',
      },
      detection: { status: 'idle', done_chunks: 0, total_chunks: 0, warnings: [], error: null },
      proposal_count: 0,
      exported: false,
    })
    vi.spyOn(api, 'startDetection').mockResolvedValue({
      doc_id: 'okdoc', status: 'running', done_chunks: 0, total_chunks: 0,
      warnings: [], error: null, proposal_count: 0,
    })
    await useStore.getState().uploadDocument(new File(['y'], 'notes.pptx'))
    const ok = useStore.getState()
    expect(ok.view).toBe('review')
    expect(ok.docId).toBe('okdoc')
    expect(ok.exportInfo).toBeNull()
  })
})

describe('scrollToPage', () => {
  afterEach(() => {
    useStore.setState(useStore.getInitialState(), true)
  })

  it('scrolls to a bare page when that page has no proposals', () => {
    useStore.setState({ proposals: [], selectedId: null, scrollTarget: null })
    useStore.getState().scrollToPage(3)
    const target = useStore.getState().scrollTarget
    expect(target?.page).toBe(3)
    expect(target?.proposalId).toBeUndefined()
    expect(useStore.getState().selectedId).toBeNull()
  })

  it('prefers selecting a non-rejected proposal on the page when one exists', () => {
    const hit = proposal('hit', 'person', 'proposed')
    hit.boxes = [{ page: 2, x0: 1, y0: 2, x1: 3, y1: 4 }]
    const other = proposal('other', 'person', 'proposed')
    other.boxes = [{ page: 0, x0: 0, y0: 0, x1: 1, y1: 1 }]
    useStore.setState({ proposals: [other, hit], selectedId: null, scrollTarget: null })
    useStore.getState().scrollToPage(2)
    expect(useStore.getState().selectedId).toBe('hit')
    expect(useStore.getState().scrollTarget).toMatchObject({ proposalId: 'hit', page: 2 })
  })
})

describe('export refused for unreviewed repeats', () => {
  it('loads the places the server added to the review list', async () => {
    const added = proposal('added', 'org', 'proposed')
    vi.spyOn(api, 'exportDocument').mockRejectedValue(new ApiError(409, 'blocked', {
      code: 'unreviewed_text', detail: 'blocked', leaks: ['page 1'],
    }))
    vi.spyOn(api, 'proposals').mockResolvedValue({ proposals: [added] })
    useStore.setState({ docId: 'doc', proposals: [], pendingReviewChanges: 0 })
    await useStore.getState().doExport()
    expect(useStore.getState().exportRefusal?.code).toBe('unreviewed_text')
    expect(useStore.getState().proposals.map((p) => p.id)).toEqual(['added'])
  })
})
