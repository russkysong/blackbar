import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import {
  bulkAcceptable,
  reviewSequence,
  reviewCompleteness,
  reviewCounts,
  useStore,
} from '../../state/store'
import type { DisplayProposal, ReviewOrder } from '../../state/store'
import type { Proposal } from '../../types'
import { IconCheck, IconChevron, IconSearch, IconTrash, IconUndo, IconWatch, IconX } from '../icons'
import { regionTitle, canReject } from '../../lib/regions'
import { PicturesPanel } from './PicturesPanel'

function SearchRedact() {
  const searchAndRedact = useStore((s) => s.searchAndRedact)
  const setExportMode = useStore((s) => s.setExportMode)
  const officeDrawAttempt = useStore((s) => s.officeDrawAttempt)
  const [query, setQuery] = useState('')
  const [replacement, setReplacement] = useState('')
  const [result, setResult] = useState<string | null>(null)
  const inputRef = useRef<HTMLInputElement>(null)

  // A blocked manual-box draw on an Office/web doc lands the user here: focus
  // the input; changing its key restarts the CSS flash animation.
  useEffect(() => {
    if (officeDrawAttempt === 0) return
    inputRef.current?.focus()
  }, [officeDrawAttempt])

  const run = async () => {
    const q = query.trim()
    if (q.length < 2) return
    const r = replacement.trim()
    const { changed: n, matched } = await searchAndRedact(q, r || undefined)
    if (n > 0 && r) {
      // a replacement only takes effect in replace mode — switch so the
      // user sees what they asked for
      setExportMode('replace')
    }
    const times = (k: number) => `${k} occurrence${k === 1 ? '' : 's'}`
    setResult(
      matched === 0
        ? `“${q}” not found`
        : n > 0
          ? `${r ? 'replacing' : 'redacted'} ${times(matched)}${r ? ` with “${r}”` : ''}`
          : `all ${times(matched)} already redacted`,
    )
    setQuery('')
    setReplacement('')
  }

  return (
    <div className="search-redact">
      <label htmlFor="redact-query">Find and redact</label>
      <div className="search-field">
      <IconSearch size={15} />
      <input
        id="redact-query"
        key={officeDrawAttempt}
        ref={inputRef}
        type="text"
        className={officeDrawAttempt > 0 ? 'flash' : undefined}
        placeholder="Redact every occurrence of…"
        value={query}
        onChange={(e) => { setQuery(e.target.value); setResult(null) }}
        onKeyDown={(e) => e.key === 'Enter' && run()}
      />
      </div>
      {(query || replacement) && (
      <div className="search-row">
      <input
        type="text"
        aria-label="Replacement text (optional)"
        placeholder="replace with… (optional)"
        title="Physically change every occurrence into this text on replace-mode export; leave empty for a black box"
        value={replacement}
        onChange={(e) => { setReplacement(e.target.value); setResult(null) }}
        onKeyDown={(e) => e.key === 'Enter' && run()}
      />
      <button className="mini" onClick={run} disabled={query.trim().length < 2}>
        {replacement.trim() ? 'Replace all' : 'Redact all'}
      </button>
      </div>
      )}
      {result && <div className="search-result" role="status">{result}</div>}
    </div>
  )
}

function ReplacementEditor({ proposal }: { proposal: Proposal }) {
  const setReplacement = useStore((s) => s.setReplacement)
  // The stand-in the page shows now, so the row says what export will write.
  const generated = useStore((s) => s.styleLabels[proposal.id])
  const [draft, setDraft] = useState<string | null>(null)
  const value = draft ?? proposal.replacement ?? ''

  const commit = async () => {
    if (draft === null) return
    await setReplacement(proposal.id, draft)
    setDraft(null)
  }

  return (
    <div className="replacement-editor" onClick={(e) => e.stopPropagation()}>
      <span className="replacement-arrow" title="Replaced with (replace-mode export)"><IconChevron size={13} /></span>
      <input
        type="text"
        aria-label="Replacement for this suggestion"
        value={value}
        placeholder={generated || 'auto pseudonym'}
        title={
          generated
            ? `Export writes “${generated}”. Type to use your own stand-in instead.`
            : 'Override the generated pseudonym for this entity; empty = stable auto-generated fake'
        }
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
      />
    </div>
  )
}

function WatchlistPanel() {
  const watchlist = useStore((s) => s.watchlist)
  const loadWatchlist = useStore((s) => s.loadWatchlist)
  const saveWatchlist = useStore((s) => s.saveWatchlist)
  const [draft, setDraft] = useState<string | null>(null)

  useEffect(() => {
    loadWatchlist()
  }, [loadWatchlist])

  const value = draft ?? watchlist.join('\n')
  return (
    <details className="watchlist">
      <summary>
        Watchlist <span className="category-count">{watchlist.length}</span>
      </summary>
      <p className="muted">
        Terms flagged in every document on this machine (one per line) — client
        names, project codenames, matter numbers. Matching is case-insensitive,
        whole-term (so short words do not hit longer ones), and tolerant of
        line wraps, tabs, and dash/fullwidth variants.
      </p>
      <textarea
        aria-label="Watchlist terms, one per line"
        rows={5}
        value={value}
        onChange={(e) => setDraft(e.target.value)}
        placeholder={'Acme Holdings LLC\nProject Falcon'}
      />
      <button
        className="mini"
        disabled={draft === null}
        onClick={async () => {
          await saveWatchlist(value.split('\n'))
          setDraft(null)
        }}
      >
        Save (applies on next Detect)
      </button>
    </details>
  )
}

const CATEGORY_LABELS: Record<string, string> = {
  person: 'People',
  org: 'Organizations',
  address: 'Addresses',
  phone: 'Phone numbers',
  email: 'Emails',
  amount: 'Amounts',
  date: 'Dates',
  date_operative: 'Dates (operative)',
  id: 'Identifiers',
  ssn: 'SSNs / ITINs',
  credit_card: 'Payment cards',
  bank: 'Bank accounts',
  gov_id: 'Government IDs',
  ip: 'IP addresses',
  url: 'URLs',
  crypto: 'Crypto wallets',
  jurisdiction: 'Jurisdictions',
  other: 'Other',
  manual: 'Manual boxes',
}

// Sensitivity badge: `high` = safe to bulk-accept (checksummed IDs, email,
// phone); `medium` = normal review; `low` = weak (propagation / single-source
// heuristic name); `review` = detected but not auto-redacted (date_operative).
const SENSITIVITY_LABEL: Record<string, string> = {
  high: 'High',
  medium: 'Medium',
  low: 'Low',
  review: 'Review',
}

const ORDER_OPTIONS: [ReviewOrder, string, string][] = [
  ['reading', 'Page', 'Top to bottom on each page. Two-column pages go line by line across both columns.'],
  ['confidence', 'Confidence', 'Most certain first'],
  ['type', 'Type', 'Grouped by kind (people, dates…), page order inside each group'],
]

export function ProposalList() {
  const proposals = useStore((s) => s.proposals)
  const selectedId = useStore((s) => s.selectedId)
  const detection = useStore((s) => s.detection)
  const scrollTo = useStore((s) => s.scrollTo)
  const setStatusForName = useStore((s) => s.setStatusForName)
  const setStatusBulk = useStore((s) => s.setStatusBulk)
  const removeProposal = useStore((s) => s.removeProposal)
  const addWatchTerm = useStore((s) => s.addWatchTerm)

  const reviewOrder = useStore((s) => s.reviewOrder)
  const setReviewOrder = useStore((s) => s.setReviewOrder)
  const autoAccepted = useStore((s) => s.autoAccepted)
  const autoStats = useStore((s) => s.autoStats)
  const autoSet = useMemo(() => new Set(autoAccepted), [autoAccepted])

  const rows = useMemo(() => reviewSequence(proposals, reviewOrder), [proposals, reviewOrder])
  // Type view keeps category headings; the other two are one flat list.
  const groups = useMemo(() => {
    const m = new Map<string, DisplayProposal[]>()
    for (const d of rows) {
      const key = reviewOrder === 'type' ? (d.proposal.span?.category ?? 'manual') : ''
      m.set(key, [...(m.get(key) ?? []), d])
    }
    return m
  }, [rows, reviewOrder])
  const autoRows = useMemo(
    () => rows.filter((d) => d.occurrences.some((p) => autoSet.has(p.id))),
    [rows, autoSet],
  )
  const nextAuto = () => {
    if (autoRows.length === 0) return
    const at = autoRows.findIndex((d) => d.occurrences.some((p) => p.id === selectedId))
    scrollTo(autoRows[(at + 1) % autoRows.length].proposal.id)
  }
  const checked = autoStats.kept + autoStats.undone
  const counts = useMemo(() => reviewCounts(proposals), [proposals])
  const complete = useMemo(() => reviewCompleteness(proposals), [proposals])
  const bulkIds = useMemo(() => bulkAcceptable(proposals).map((p) => p.id), [proposals])
  const highIds = useMemo(
    () => proposals
      .filter((p) => p.status === 'proposed' && p.span?.sensitivity === 'high')
      .map((p) => p.id),
    [proposals],
  )

  if (proposals.length === 0) {
    const status = detection?.status
    let empty: ReactNode
    if (status === 'running') {
      empty = <>Detecting sensitive text…</>
    } else if (status === 'error') {
      empty = (
        <>
          Detection failed{detection?.error ? `: ${detection.error}` : '.'}
          <br />
          Try <strong>Detect</strong> again, or draw boxes / search-redact below.
        </>
      )
    } else if (status === 'done') {
      empty = (
        <>
          No proposals found.
          <br />
          Draw boxes on the document, or type a term above to redact every occurrence.
        </>
      )
    } else {
      empty = (
        <>
          Waiting for detection…
          <br />
          Detection starts after upload. You can also draw boxes or search-redact.
        </>
      )
    }
    return (
      <aside className="sidebar">
        <SearchRedact />
        <div className="sidebar-empty" aria-live="polite">{empty}</div>
        <PicturesPanel />
        <WatchlistPanel />
      </aside>
    )
  }

  const completePct = Math.round(complete * 100)
  const reviewDone = counts.pending === 0

  return (
    <aside className="sidebar">
      <SearchRedact />
      <div className="change-summary">
        <div className="change-summary-head">
          <span className="change-summary-title">
            {!reviewDone
              ? `${counts.pending} open change${counts.pending === 1 ? '' : 's'}`
              : autoRows.length > 0
                ? `${autoRows.length} auto pick${autoRows.length === 1 ? '' : 's'} to check`
                : 'All changes reviewed'}
          </span>
          <span className="change-summary-pct">{completePct}%</span>
        </div>
        <div
          className={`review-meter${reviewDone ? ' complete' : ''}`}
          role="progressbar"
          aria-valuenow={completePct}
          aria-valuemin={0}
          aria-valuemax={100}
          aria-label="Review completeness"
          title={`${completePct}% reviewed`}
        >
          {counts.accepted > 0 && <span className="seg seg-accepted" style={{ flexGrow: counts.accepted }} />}
          {counts.rejected > 0 && <span className="seg seg-rejected" style={{ flexGrow: counts.rejected }} />}
          {counts.pending > 0 && <span className="seg seg-pending" style={{ flexGrow: counts.pending }} />}
        </div>
        <div className="sidebar-summary">
          <span className="legend legend-pending"><b>{counts.pending}</b> open</span>
          <span className="legend legend-accepted"><b>{counts.accepted}</b> accepted</span>
          <span className="legend legend-rejected"><b>{counts.rejected}</b> rejected</span>
        </div>
        {(autoRows.length > 0 || checked > 0) && (
          <div className="auto-check">
            {autoRows.length > 0 && (
              <button
                className="mini"
                onClick={nextAuto}
                title="Blacked out by the app, not by you yet. Jump to the next one; press a to keep it or r to undo it."
              >
                Check {autoRows.length} auto pick{autoRows.length === 1 ? '' : 's'}
              </button>
            )}
            {checked > 0 && (
              <span
                className="auto-tally"
                title="Auto picks you have checked on this machine, across documents. Unchecked picks are not counted."
              >
                Auto picks kept: {autoStats.kept} of {checked} ({Math.round((autoStats.kept / checked) * 100)}%)
              </span>
            )}
          </div>
        )}
        {(bulkIds.length > 0 || highIds.length > 0) && (
          <div className="sidebar-bulk">
            {bulkIds.length > 0 && (
              <button
                className="mini primary"
                onClick={() => setStatusBulk(bulkIds, 'accepted')}
                title="Accept pending proposals with medium or high sensitivity. Low-sensitivity and review-tier proposals need individual review."
              >
                <IconCheck size={13} />
                Accept {bulkIds.length} medium/high
              </button>
            )}
            {highIds.length > 0 && (
              <button
                className="mini"
                onClick={() => setStatusBulk(highIds, 'accepted')}
                aria-label={`Accept ${highIds.length} high only`}
                title="Accept only high-sensitivity proposals (checksummed IDs, email, phone)"
              >
                {highIds.length} high only
              </button>
            )}
          </div>
        )}
      </div>
      <div className="review-order">
        <span className="review-order-label" id="review-order-label">Order</span>
        <div className="segmented" role="radiogroup" aria-labelledby="review-order-label">
        {ORDER_OPTIONS.map(([value, text, hint]) => (
          <button
            key={value}
            role="radio"
            aria-checked={reviewOrder === value}
            className="segment-btn"
            title={hint}
            onClick={() => setReviewOrder(value)}
          >
            {text}
          </button>
        ))}
        </div>
      </div>
      <div className="sidebar-groups">
        {[...groups.entries()].map(([category, items]) => (
          <CategoryGroup
            key={category || reviewOrder}
            label={category ? (CATEGORY_LABELS[category] ?? category) : null}
            items={items}
            autoSet={autoSet}
            selectedId={selectedId}
            onSelect={scrollTo}
            onStatus={setStatusForName}
            onBulk={setStatusBulk}
            onDelete={removeProposal}
            onWatch={addWatchTerm}
          />
        ))}
      </div>
      <PicturesPanel />
      <WatchlistPanel />
    </aside>
  )
}

const ROW_ESTIMATE_PX = 64
const VIRTUALIZE_THRESHOLD = 40
const OVERSCAN = 8

/** Window the proposal rows so long categories stay O(visible), not O(all). */
function VirtualizedItems({
  items,
  renderItem,
}: {
  items: DisplayProposal[]
  renderItem: (item: DisplayProposal, index: number) => ReactNode
}) {
  const scrollerRef = useRef<HTMLDivElement>(null)
  const [range, setRange] = useState({ start: 0, end: VIRTUALIZE_THRESHOLD })

  const updateRange = useCallback(() => {
    const el = scrollerRef.current
    if (!el) return
    // Walk up to the scrolling sidebar.
    let scrollParent: HTMLElement | null = el.parentElement
    while (scrollParent && scrollParent !== document.body) {
      const style = getComputedStyle(scrollParent)
      if (style.overflowY === 'auto' || style.overflowY === 'scroll') break
      scrollParent = scrollParent.parentElement
    }
    const root = scrollParent ?? el
    const rootTop = root.getBoundingClientRect().top
    const viewH = root.clientHeight
    const elTop = el.getBoundingClientRect().top - rootTop + root.scrollTop
    const scroll = root.scrollTop
    const start = Math.max(0, Math.floor((scroll - elTop) / ROW_ESTIMATE_PX) - OVERSCAN)
    const end = Math.min(
      items.length,
      Math.ceil((scroll - elTop + viewH) / ROW_ESTIMATE_PX) + OVERSCAN,
    )
    setRange((prev) => (prev.start === start && prev.end === end ? prev : { start, end }))
  }, [items.length])

  useEffect(() => {
    updateRange()
    const el = scrollerRef.current
    let scrollParent: HTMLElement | null = el?.parentElement ?? null
    while (scrollParent && scrollParent !== document.body) {
      const style = getComputedStyle(scrollParent)
      if (style.overflowY === 'auto' || style.overflowY === 'scroll') break
      scrollParent = scrollParent.parentElement
    }
    const root = scrollParent ?? window
    root.addEventListener('scroll', updateRange, { passive: true })
    window.addEventListener('resize', updateRange)
    return () => {
      root.removeEventListener('scroll', updateRange)
      window.removeEventListener('resize', updateRange)
    }
  }, [updateRange])

  if (items.length <= VIRTUALIZE_THRESHOLD) {
    return <ul>{items.map((item, i) => renderItem(item, i))}</ul>
  }

  const start = Math.min(range.start, Math.max(0, items.length - 1))
  const end = Math.max(start, Math.min(range.end, items.length))
  const padTop = start * ROW_ESTIMATE_PX
  const padBottom = Math.max(0, (items.length - end) * ROW_ESTIMATE_PX)

  return (
    <div ref={scrollerRef} className="virtualized-items">
      <ul style={{ paddingTop: padTop, paddingBottom: padBottom }}>
        {items.slice(start, end).map((item, i) => renderItem(item, start + i))}
      </ul>
    </div>
  )
}

function CategoryGroup({
  label, items, autoSet, selectedId, onSelect, onStatus, onBulk, onDelete, onWatch,
}: {
  label: string | null
  items: DisplayProposal[]
  autoSet: Set<string>
  selectedId: string | null
  onSelect: (id: string) => void
  onStatus: (id: string, status: 'accepted' | 'rejected' | 'proposed') => void
  onBulk: (ids: string[], status: 'accepted' | 'rejected') => void
  onDelete: (id: string) => void
  onWatch: (term: string) => void
}) {
  const pending = bulkAcceptable(items.flatMap((item) => item.occurrences))
  const exportMode = useStore((s) => s.exportMode)
  const renderRow = (item: DisplayProposal) => {
    const p = item.proposal
    const label = p.span ? p.span.text : regionTitle(p)
    const isAuto = item.occurrences.some((o) => autoSet.has(o.id))
    const rejectable = canReject(p)
    return (
    <li
      key={p.id}
      role="option"
      aria-selected={item.occurrences.some((o) => o.id === selectedId)}
      tabIndex={0}
      aria-keyshortcuts="Enter Space a r Delete"
      className={`proposal-item status-${p.status}${isAuto ? ' auto' : ''}${item.occurrences.some((o) => o.id === selectedId) ? ' selected' : ''}`}
      onClick={() => onSelect(p.id)}
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget) return
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onSelect(p.id)
        }
      }}
    >
      <span className="change-bar" aria-hidden="true" />
      <div className="proposal-body">
      <div className="proposal-text" title={label}>{label}</div>
      <div
        className="proposal-meta"
        title={p.span ? `Found by ${p.span.sources.join(' + ')} · ${Math.round(p.span.confidence * 100)}% confidence` : undefined}
      >
        {item.pageNumbers.length > 0 && <span>p.{item.pageNumbers.join(', ')}</span>}
        {isAuto && (
          <span className="auto-badge" title="Blacked out by the app. Press a or ✓ to keep it, r or ✕ to undo.">
            Auto · check
          </span>
        )}
        {p.span && p.span.confidence < 0.8 && (
          <span className="confidence weak">
            {Math.round(p.span.confidence * 100)}% sure
          </span>
        )}
        {p.span?.sensitivity && p.span.sensitivity !== 'medium' && (
          <span
            className={`sensitivity sensitivity-${p.span.sensitivity}`}
            title={
              p.span.sensitivity === 'high'
                ? 'Sensitivity: high — safe to bulk-accept (not yet redacted)'
                : `Sensitivity: ${p.span.sensitivity}`
            }
          >
            {SENSITIVITY_LABEL[p.span.sensitivity] ?? p.span.sensitivity}
          </span>
        )}
      </div>
      {exportMode === 'replace' && p.status === 'accepted' && p.span && (
        <ReplacementEditor proposal={p} />
      )}
      </div>
      <div className="proposal-actions" onClick={(e) => e.stopPropagation()}>
        {(p.status !== 'accepted' || isAuto) && (
          <button
            className="icon-btn accept"
            aria-label={isAuto ? `Keep ${label}` : `Accept ${label}`}
            title={isAuto ? 'Keep this auto pick (a)' : 'Accept (a)'}
            onClick={() => onStatus(p.id, 'accepted')}
          >
            <IconCheck />
          </button>
        )}
        {p.status !== 'rejected' && rejectable && (
          <button
            className="icon-btn reject"
            aria-label={`Reject ${label}`}
            title="Reject (r)"
            onClick={() => onStatus(p.id, 'rejected')}
          >
            <IconX />
          </button>
        )}
        {p.status !== 'proposed' && p.span && (
          <button className="icon-btn undo" onClick={() => onStatus(p.id, 'proposed')} title="Reset to open" aria-label={`Reset ${label}`}>
            <IconUndo />
          </button>
        )}
        {p.span && (
          <button className="icon-btn watch" onClick={() => onWatch(p.span!.text)} title="Add to watchlist" aria-label={`Watchlist ${label}`}>
            <IconWatch />
          </button>
        )}
        {!p.span && !rejectable && (
          <button className="icon-btn reject" onClick={() => onDelete(p.id)} title={p.scope ? 'Remove this redaction' : 'Delete manual box'} aria-label={`Remove ${label}`}>
            <IconTrash />
          </button>
        )}
      </div>
    </li>
    )
  }
  const list = <VirtualizedItems items={items} renderItem={renderRow} />
  if (label === null) return <div className="category-group flat">{list}</div>
  return (
    <details open className="category-group">
      <summary>
        <span className="category-name">{label}</span>
        <span className="category-count">{items.length}</span>
        {pending.length > 0 && (
          <button
            className="mini"
            onClick={(e) => {
              e.preventDefault()
              onBulk(pending.map((p) => p.id), 'accepted')
            }}
            title="Accept pending medium/high-sensitivity proposals in this group"
          >
            Accept {pending.length}
          </button>
        )}
      </summary>
      {list}
    </details>
  )
}
