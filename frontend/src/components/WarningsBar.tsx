import { useStore } from '../state/store'
import { localOcrReady, ocrSkipGroupedMessages } from '../lib/ocrSkip'
import { unsurePlaces, unsureMessage } from '../lib/unsure'
import { useSystem } from '../state/system'

export function WarningsBar() {
  const meta = useStore((s) => s.meta)
  const detection = useStore((s) => s.detection)
  const error = useStore((s) => s.error)
  const clearError = useStore((s) => s.clearError)
  const proposals = useStore((s) => s.proposals)
  const scrollToPage = useStore((s) => s.scrollToPage)
  const tools = useStore((s) => s.config?.tools)
  const stopped = useSystem((s) => s.link === 'stopped')

  const warnings: {
    level: 'error' | 'warn'
    text: string
    page?: number
    announcement?: boolean
  }[] = []

  // Manual boxes are skipped at export for non-PDF docs (no text offsets).
  // New draws are blocked at the source; this covers boxes that already exist
  // (restored sessions, API clients) so the skip is never a surprise.
  const staleBoxes = meta && meta.kind !== 'pdf'
    ? proposals.filter((p) => p.span == null && !p.scope && p.status !== 'rejected')
    : []
  if (staleBoxes.length > 0) {
    warnings.push({
      level: 'warn',
      text:
        `${staleBoxes.length} manual box(es) will NOT be applied to ` +
        `${meta!.kind.toUpperCase()} output — manual boxes have no text position in this ` +
        'format. Delete them and use “Redact every occurrence of…” in the sidebar.',
    })
  }

  // The stopped banner already says it, and how to start again.
  if (error && !stopped) warnings.push({ level: 'error', text: error })
  if (detection?.error) warnings.push({ level: 'error', text: `Detection failed: ${detection.error}` })
  // SystemBanners offers the missing reader for these pages.
  const offered = (reason: string | null | undefined) =>
    tools !== undefined && (reason === 'unavailable' || (!reason && !localOcrReady(tools)))
  const unOcrd = meta?.scanned_pages.filter((s) => !s.ocr_used && !offered(s.ocr_skip_reason)) ?? []
  const ocrd = meta?.scanned_pages.filter((s) => s.ocr_used) ?? []
  const detectionDone = detection?.status === 'done'
  if (unOcrd.length > 0) {
    for (const text of ocrSkipGroupedMessages(unOcrd, detectionDone)) {
      const firstPage = unOcrd[0]?.page
      warnings.push({
        level: 'error',
        text,
        page: firstPage,
        announcement: true,
      })
    }
  }
  if (ocrd.length > 0) {
    const pages = ocrd.map((s) => s.page + 1).join(', ')
    warnings.push({
      level: 'warn',
      text:
        `${ocrd.length === 1 ? `Page ${pages} was` : `Pages ${pages} were`} read with OCR — recognition can misread, so review ` +
        'proposals on those pages carefully (low-confidence ones especially).',
      page: ocrd[0]?.page,
      announcement: true,
    })
  }
  const unsure = unsurePlaces(meta, proposals)
  if (unsure.length > 0) {
    warnings.push({ level: 'warn', text: unsureMessage(unsure), page: unsure[0].page, announcement: true })
  }
  // X-ray leak scan: the SOURCE had text hidden under opaque fills. The
  // export is clean either way — this is about the uploaded file, reported
  // so the reviewer knows where to look. GET /documents/{id}/leaks lists them.
  if (meta?.source_had_covered_text) {
    warnings.push({
      level: 'warn',
      text:
        'The uploaded file had text hidden under black or coloured boxes — ' +
        'visible text underneath can still be copied out of it. Review carefully before exporting.',
    })
  }
  for (const w of detection?.warnings ?? []) {
    // The line about OCR pages above already says it, with their numbers.
    if (ocrd.length > 0 && w.startsWith('OCR indexed ')) continue
    warnings.push({ level: 'warn', text: w })
  }

  if (warnings.length === 0) return null

  const pageCount = meta?.page_count ?? 0
  const canGoToPage = (page: number) => page >= 0 && page < pageCount

  return (
    <div className="warnings-bar" aria-live="polite">
      {warnings.map((w, i) => (
        <div
          key={i}
          className={`warning ${w.level}`}
          role={w.announcement || w.level === 'error' ? 'alert' : 'status'}
        >
          <span>{w.text}</span>
          <span className="warning-actions">
            {w.page != null && (
              <button
                type="button"
                className="mini"
                onClick={() => scrollToPage(w.page!)}
                disabled={!canGoToPage(w.page!)}
                title={
                  canGoToPage(w.page!)
                    ? `Jump to page ${w.page + 1}`
                    : `Page ${w.page + 1} is not available in this document`
                }
              >
                Go to p.{w.page + 1}
              </button>
            )}
            {w.text === error && (
              <button className="mini" onClick={clearError}>dismiss</button>
            )}
          </span>
        </div>
      ))}
    </div>
  )
}
