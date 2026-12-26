import { useEffect, useRef, useState } from 'react'
import * as pdfjsLib from 'pdfjs-dist'
import type { PDFDocumentProxy } from 'pdfjs-dist'
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url'

pdfjsLib.GlobalWorkerOptions.workerSrc = workerUrl

/** Server-burned redacted PDF, drawn with pdf.js so preview works without a native PDF plugin. */
export function PreviewPdf({ url, zoom = 1 }: { url: string; zoom?: number }) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null)
  const [width, setWidth] = useState(640)
  const frameRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    const el = frameRef.current
    if (!el) return
    const update = () => setWidth(Math.max(240, el.clientWidth - 24))
    const observer = new ResizeObserver(update)
    observer.observe(el)
    update()
    return () => observer.disconnect()
  }, [])

  useEffect(() => {
    let cancelled = false
    const task = pdfjsLib.getDocument({ url })
    task.promise.then((doc) => {
      if (cancelled) {
        doc.loadingTask.destroy()
        return
      }
      setPdf(doc)
    })
    return () => {
      cancelled = true
      task.destroy()
      setPdf(null)
    }
  }, [url])

  const pageWidth = Math.round(width * Math.max(0.5, zoom))

  return (
    <div
      className="preview-frame preview-pages"
      ref={frameRef}
      title="Redacted preview"
      role="region"
      aria-label="Redacted preview"
    >
      {pdf ? (
        Array.from({ length: pdf.numPages }, (_, i) => (
          <PreviewPage key={`${url}:${i}:${pageWidth}`} pdf={pdf} pageNumber={i + 1} width={pageWidth} />
        ))
      ) : (
        <p className="hint">Rendering redacted preview…</p>
      )}
    </div>
  )
}

function PreviewPage({
  pdf,
  pageNumber,
  width,
}: {
  pdf: PDFDocumentProxy
  pageNumber: number
  width: number
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const [height, setHeight] = useState(Math.round(width * 11 / 8.5))

  useEffect(() => {
    let cancelled = false
    ;(async () => {
      const page = await pdf.getPage(pageNumber)
      if (cancelled) return
      const unscaled = page.getViewport({ scale: 1 })
      const scale = width / unscaled.width
      const dpr = window.devicePixelRatio || 1
      const viewport = page.getViewport({ scale: scale * dpr })
      const canvas = canvasRef.current
      if (!canvas) return
      canvas.width = viewport.width
      canvas.height = viewport.height
      const ctx = canvas.getContext('2d')
      if (!ctx) return
      await page.render({ canvasContext: ctx, viewport, canvas }).promise.catch(() => {})
      if (!cancelled) setHeight(Math.round(unscaled.height * scale))
    })()
    return () => {
      cancelled = true
    }
  }, [pdf, pageNumber, width])

  return (
    <canvas
      ref={canvasRef}
      className="preview-page"
      style={{ width, height }}
      aria-label={`Redacted page ${pageNumber}`}
    />
  )
}
