import { memo, useEffect, useRef, useState } from 'react'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import type { Proposal } from '../../types'
import { textRunsFromPdfContent, type PageTextRun } from '../../lib/pageTextStyle'
import { OverlayLayer } from './OverlayLayer'
import { RegionActions } from './RegionActions'

/**
 * One page: a lazily-rendered canvas plus the interactive overlay.
 * Rendering is virtualized with an IntersectionObserver — only pages near
 * the viewport hold a rendered canvas, keeping memory flat on 100-page docs.
 */
export const PageView = memo(function PageView({
  pdf, pageNo, widthPx, heightPx, scale, pageProposals, pageHeightPt,
}: {
  pdf: PDFDocumentProxy | null
  pageNo: number
  widthPx: number
  heightPx: number
  scale: number
  pageProposals: Proposal[]
  pageHeightPt: number
}) {
  const holderRef = useRef<HTMLDivElement>(null)
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [visible, setVisible] = useState(false)
  const [rendered, setRendered] = useState(false)
  const [textRuns, setTextRuns] = useState<PageTextRun[]>([])

  useEffect(() => {
    const el = holderRef.current
    if (!el) return
    const observer = new IntersectionObserver(
      ([entry]) => setVisible(entry.isIntersecting),
      { rootMargin: '600px 0px' },
    )
    observer.observe(el)
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    if (!pdf || !visible) {
      setRendered(false)
      return
    }
    let cancelled = false
    ;(async () => {
      const page = await pdf.getPage(pageNo + 1)
      if (cancelled) return
      const canvas = canvasRef.current
      if (!canvas) return
      const dpr = window.devicePixelRatio || 1
      const viewport = page.getViewport({ scale: scale * dpr })
      canvas.width = viewport.width
      canvas.height = viewport.height
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      await page.render({ canvasContext: ctx, viewport, canvas }).promise.catch(() => {})
      const content = await page.getTextContent()
      if (cancelled) return
      const items = content.items.flatMap((it) => ('str' in it ? [it] : []))
      setTextRuns(textRunsFromPdfContent(items, pageHeightPt, content.styles))
      if (!cancelled) setRendered(true)
    })()
    return () => {
      cancelled = true
    }
  }, [pdf, pageNo, scale, visible, pageHeightPt])

  return (
    <div
      className="page-holder"
      ref={holderRef}
      style={{ width: widthPx, height: heightPx }}
      data-page={pageNo}
    >
      <canvas
        ref={canvasRef}
        className="page-canvas"
        style={{ width: widthPx, height: heightPx, opacity: visible && rendered ? 1 : 0 }}
      />
      {!rendered && <div className="page-placeholder">page {pageNo + 1}</div>}
      <OverlayLayer
        pageNo={pageNo}
        scale={scale}
        widthPx={widthPx}
        heightPx={heightPx}
        pageProposals={pageProposals}
        textRuns={textRuns}
      />
      <RegionActions pageNo={pageNo} scale={scale} />
    </div>
  )
})
