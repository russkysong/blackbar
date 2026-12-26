import { useEffect, useMemo, useRef, useState } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'
import { api } from '../../api/client'
import { indexProposalsByPage, useStore } from '../../state/store'
import { PageView } from './PageView'
import { IconMinus, IconPlus } from '../icons'
import { ZOOM_MAX, ZOOM_MIN, stepZoom } from '../../lib/zoom'

const EMPTY_PAGE_PROPOSALS: import('../../types').Proposal[] = []

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

const PAGE_GAP = 16

export function PdfViewer() {
  const docId = useStore((s) => s.docId)
  const meta = useStore((s) => s.meta)
  const scrollTarget = useStore((s) => s.scrollTarget)
  const proposals = useStore((s) => s.proposals)
  const exportMode = useStore((s) => s.exportMode)
  const setExportMode = useStore((s) => s.setExportMode)
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [zoom, setZoom] = useState(1.0)
  const containerRef = useRef<HTMLDivElement>(null)
  const [containerWidth, setContainerWidth] = useState(800)

  useEffect(() => {
    if (!docId) return
    let cancelled = false
    const task = pdfjsLib.getDocument({ url: api.fileUrl(docId) })
    task.promise.then((doc) => {
      if (!cancelled) setPdf(doc)
      else doc.loadingTask.destroy()
    })
    return () => {
      cancelled = true
      task.destroy()
    }
  }, [docId])

  useEffect(() => {
    const el = containerRef.current
    if (!el) return
    const observer = new ResizeObserver(() => setContainerWidth(el.clientWidth))
    observer.observe(el)
    setContainerWidth(el.clientWidth)
    return () => observer.disconnect()
  }, [])

  // Fit-width scale for the widest page (with side breathing room), then user zoom.
  const scale = useMemo(() => {
    if (!meta) return 1
    const maxPtWidth = Math.max(...meta.page_sizes.map(([w]) => w))
    // Breathing room each side so the page isn't cramped against the column edges.
    // Narrow panes keep just enough for the margin change bars.
    const sideInset = containerWidth < 560 ? 48 : 96
    return ((containerWidth - sideInset) / maxPtWidth) * zoom
  }, [meta, containerWidth, zoom])

  // Build once per proposals change so each page is O(1) lookup, not O(proposals).
  const proposalsByPage = useMemo(() => indexProposalsByPage(proposals), [proposals])

  // Scroll to a proposal box, or to the top of a bare page target (WarningsBar
  // "Go to p.N" on unscanned pages with zero proposals).
  useEffect(() => {
    if (!scrollTarget || !meta || !containerRef.current) return
    let page: number | undefined
    let y0 = 0
    if (scrollTarget.proposalId) {
      const proposal = proposals.find((p) => p.id === scrollTarget.proposalId)
      const box = proposal?.boxes[0]
      if (box) {
        page = box.page
        y0 = box.y0
      }
    }
    if (page == null && typeof scrollTarget.page === 'number') {
      page = scrollTarget.page
      y0 = 0
    }
    if (page == null || page < 0 || page >= meta.page_sizes.length) return
    let offset = 0
    for (let i = 0; i < page; i++) {
      offset += meta.page_sizes[i][1] * scale + PAGE_GAP
    }
    offset += y0 * scale
    containerRef.current.scrollTo({ top: Math.max(0, offset - 160), behavior: 'smooth' })
    // proposals deliberately omitted: re-firing on status change would yank scroll.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [scrollTarget, meta, scale])

  const viewerTitle =
    exportMode === 'label'
      ? 'Document · labelled'
      : exportMode === 'replace'
        ? 'Document · replaced'
        : 'Original document'

  if (!meta) return null

  return (
    <div className="viewer-pane">
      <div className="viewer-toolbar">
        <h2 className="sr-only">{viewerTitle}</h2>
        <span className="toolbar-label" id="redaction-style-label">Redact as</span>
        <div className="segmented" role="radiogroup" aria-labelledby="redaction-style-label">
          {(
            [
              { value: 'box' as const, label: 'Black out' },
              { value: 'label' as const, label: 'Label' },
              { value: 'replace' as const, label: 'Replace', title: 'Replace: stand-in text. Pictures and scans use Label.' },
            ]
          ).map((m) => (
            <label key={m.value} className="segment" title={'title' in m ? m.title : m.label}>
              <input
                type="radio"
                name="viewer-export-mode"
                checked={exportMode === m.value}
                onChange={() => setExportMode(m.value)}
              />
              <span>{m.label}</span>
            </label>
          ))}
        </div>
        <div className="zoom-group" role="group" aria-label="Zoom">
          <button className="icon-btn" onClick={() => setZoom((z) => stepZoom(z, -1))} disabled={zoom <= ZOOM_MIN} title="Zoom out" aria-label="Zoom out original document"><IconMinus /></button>
          <button
            className="zoom-label"
            onClick={() => setZoom(1)}
            disabled={zoom === 1}
            title="Reset zoom"
            aria-label={`Zoom ${Math.round(zoom * 100)}%, reset to 100%`}
          >
            {Math.round(zoom * 100)}%
          </button>
          <button className="icon-btn" onClick={() => setZoom((z) => stepZoom(z, 1))} disabled={zoom >= ZOOM_MAX} title="Zoom in" aria-label="Zoom in original document"><IconPlus /></button>
        </div>
      </div>
      <div className="viewer-scroll" ref={containerRef}>
        {meta.page_sizes.map(([w, h], pageNo) => (
          <PageView
            key={pageNo}
            pdf={pdf}
            pageNo={pageNo}
            widthPx={w * scale}
            heightPx={h * scale}
            scale={scale}
            pageHeightPt={h}
            pageProposals={proposalsByPage.get(pageNo) ?? EMPTY_PAGE_PROPOSALS}
          />
        ))}
      </div>
    </div>
  )
}
