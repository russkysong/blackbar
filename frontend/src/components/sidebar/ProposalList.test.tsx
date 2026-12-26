import { describe, expect, it } from 'vitest'
import { groupByCategory, groupProposalsForDisplay, indexProposalsByPage } from '../../state/store'
import type { Proposal } from '../../types'

function proposal(id: string, text: string, category: string, page: number): Proposal {
  return {
    id,
    status: 'proposed',
    boxes: [{ page, x0: 0, y0: 0, x1: 10, y1: 10 }],
    span: {
      start: page,
      end: page + text.length,
      text,
      category: category as never,
      confidence: 1,
      sources: ['regex'],
      sensitivity: 'medium',
    },
    replacement: null,
  }
}

describe('groupProposalsForDisplay', () => {
  it('renders repeated detected text once per category and aggregates its pages', () => {
    const groups = groupByCategory([
      proposal('alice-page-1', 'Alice', 'person', 0),
      proposal('alice-page-3', 'Alice', 'person', 2),
      proposal('alice-org', 'Alice', 'org', 4),
    ])

    const people = groupProposalsForDisplay(groups.get('person') ?? [])
    const organizations = groupProposalsForDisplay(groups.get('org') ?? [])

    expect(people).toHaveLength(1)
    expect(people[0].proposal.id).toBe('alice-page-1')
    expect(people[0].pageNumbers).toEqual([1, 3])
    expect(organizations).toHaveLength(1)
  })

  it('keeps manual boxes separate', () => {
    const manualOne = { ...proposal('manual-one', 'ignored', 'person', 0), span: null }
    const manualTwo = { ...proposal('manual-two', 'ignored', 'person', 1), span: null }

    const grouped = groupProposalsForDisplay([manualOne, manualTwo])

    expect(grouped).toHaveLength(2)
    expect(grouped.map((item) => item.proposal.id)).toEqual(['manual-one', 'manual-two'])
  })

  it('sorts aggregated page numbers numerically', () => {
    const grouped = groupProposalsForDisplay([
      proposal('alice-page-3', 'Alice', 'person', 2),
      proposal('alice-page-1', 'Alice', 'person', 0),
    ])

    expect(grouped[0].pageNumbers).toEqual([1, 3])
  })
})

describe('indexProposalsByPage', () => {
  it('indexes non-rejected proposals by page in one pass', () => {
    const byPage = indexProposalsByPage([
      proposal('a', 'Alice', 'person', 0),
      proposal('b', 'Bob', 'person', 2),
      { ...proposal('c', 'Carol', 'person', 0), status: 'rejected' },
      {
        ...proposal('d', 'Acme', 'org', 1),
        boxes: [
          { page: 1, x0: 0, y0: 0, x1: 10, y1: 10 },
          { page: 2, x0: 0, y0: 0, x1: 10, y1: 10 },
        ],
      },
    ])

    expect([...byPage.keys()].sort()).toEqual([0, 1, 2])
    expect(byPage.get(0)?.map((p) => p.id)).toEqual(['a'])
    expect(byPage.get(1)?.map((p) => p.id)).toEqual(['d'])
    expect(byPage.get(2)?.map((p) => p.id)).toEqual(['b', 'd'])
  })
})
