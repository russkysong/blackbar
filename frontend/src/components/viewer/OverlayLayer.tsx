import { memo, useCallback, useLayoutEffect, useRef, useState } from 'react'
import type { MouseEvent as ReactMouseEvent } from 'react'
import { boxToPixels, clampRect, dragToRect, pixelsToBox } from '../../lib/coords'
import type { PixelRect } from '../../lib/coords'
import { fitOverlayText, preferredFontSize, splitAcrossBoxes } from '../../lib/fitOverlayText'
import { styleForBox, type PageTextRun } from '../../lib/pageTextStyle'
import { useStore } from '../../state/store'
import { isImageContent, regionTitle } from '../../lib/regions'
import { unsurePlaces } from '../../lib/unsure'
import type { Proposal } from '../../types'

const MIN_DRAW_PX = 6
const HANDLES = ['nw', 'n', 'ne', 'e', 'se', 's', 'sw', 'w'] as const
type Handle = (typeof HANDLES)[number]

interface DragState {
  kind: 'draw' | 'resize'
  proposalId?: string
  boxIndex?: number
  handle?: Handle
  startX: number
  startY: number
  origin?: PixelRect
  current: PixelRect
}

/** Interactive redaction boxes for one page (HTML divs over the canvas). */
export const OverlayLayer = memo(function OverlayLayer({
  pageNo, scale, widthPx, heightPx, pageProposals, textRuns,
}: {
  pageNo: number
  scale: number
  widthPx: number
  heightPx: number
  /** Non-rejected proposals that have a box on this page (from page→proposals index). */
  pageProposals: Proposal[]
  /** PDF.js text runs on this page (for matching overlay type to the document). */
  textRuns: PageTextRun[]
}) {
  const selectedId = useStore((s) => s.selectedId)
  const select = useStore((s) => s.select)
  const addBox = useStore((s) => s.addBox)
  const updateBoxes = useStore((s) => s.updateBoxes)
  // Manual boxes only apply to PDF/image output — on Office/web docs the
  // export skips them (no text offsets), so drawing is blocked at the source
  // and the user is pointed to search-and-redact.
  const kind = useStore((s) => s.meta?.kind)
  const noteOfficeDrawAttempt = useStore((s) => s.noteOfficeDrawAttempt)
  const styleLabels = useStore((s) => s.styleLabels)
  const exportMode = useStore((s) => s.exportMode)
  const meta = useStore((s) => s.meta)
  const drawable = kind == null || kind === 'pdf'
  const layerRef = useRef<HTMLDivElement>(null)
  const [drag, setDrag] = useState<DragState | null>(null)

  const localPoint = useCallback((e: ReactMouseEvent | MouseEvent) => {
    const rect = layerRef.current!.getBoundingClientRect()
    return { x: e.clientX - rect.left, y: e.clientY - rect.top }
  }, [])

  const beginDrag = (state: DragState) => {
    setDrag(state)
    const move = (e: MouseEvent) => {
      const { x, y } = localPoint(e)
      setDrag((d) => (d ? { ...d, current: computeRect(d, x, y, widthPx, heightPx) } : d))
    }
    const up = (e: MouseEvent) => {
      window.removeEventListener('mousemove', move)
      window.removeEventListener('mouseup', up)
      const { x, y } = localPoint(e)
      setDrag((d) => {
        if (d) finishDrag({ ...d, current: computeRect(d, x, y, widthPx, heightPx) })
        return null
      })
    }
    window.addEventListener('mousemove', move)
    window.addEventListener('mouseup', up)
  }

  const finishDrag = (d: DragState) => {
    if (d.kind === 'draw') {
      if (d.current.width >= MIN_DRAW_PX && d.current.height >= MIN_DRAW_PX) {
        addBox(pixelsToBox(pageNo, d.current, scale))
      }
      return
    }
    if (d.kind === 'resize' && d.proposalId !== undefined && d.boxIndex !== undefined) {
      const proposal = useStore.getState().proposals.find((p) => p.id === d.proposalId)
      if (!proposal) return
      const boxes = proposal.boxes.map((b, i) =>
        i === d.boxIndex ? pixelsToBox(pageNo, d.current, scale) : b,
      )
      updateBoxes(d.proposalId, boxes)
    }
  }

  const onLayerMouseDown = (e: ReactMouseEvent) => {
    if (e.target !== layerRef.current || e.button !== 0) return
    e.preventDefault()
    select(null)
    if (!drawable) {
      noteOfficeDrawAttempt()
      return
    }
    const { x, y } = localPoint(e)
    beginDrag({
      kind: 'draw',
      startX: x,
      startY: y,
      current: { left: x, top: y, width: 0, height: 0 },
    })
  }

  return (
    <div
      className={`overlay-layer${drawable ? '' : ' no-draw'}`}
      ref={layerRef}
      onMouseDown={onLayerMouseDown}
    >
      {unsurePlaces(meta, pageProposals, pageNo).map((box) => (
        <div
          key={`unsure-${box.x0}-${box.y0}`}
          className="unsure-place"
          aria-hidden="true"
          style={boxToPixels(box, scale)}
        />
      ))}
      {pageProposals.map((p) =>
        p.boxes.map((box, boxIndex) => {
          if (box.page !== pageNo) return null
          const isDragged =
            drag?.kind === 'resize' && drag.proposalId === p.id && drag.boxIndex === boxIndex
          const px = isDragged && drag ? drag.current : boxToPixels(box, scale)
          const selected = p.id === selectedId
          // Label / Replace: the substitute stays inside the original box so it
          // never covers neighbouring words. A wrapped span (one box per line)
          // gets the substitute split across its lines, word by word.
          const styled = p.status === 'accepted' && exportMode !== 'box'
          const fullText = styled ? styleLabels[p.id] : undefined
          const pdfStyle = fullText ? styleForBox(box, textRuns) : null
          const fontSizePx = preferredFontSize(
            px.height,
            pdfStyle ? pdfStyle.fontSizePt * scale : undefined,
          )
          const styleText = fullText
            ? splitAcrossBoxes(
                fullText,
                p.boxes.map((b) => (b.x1 - b.x0) * scale),
                fontSizePx,
                pdfStyle?.fontFamily,
              )[boxIndex] || undefined
            : undefined
          const fitted = styleText
            ? fitOverlayText(styleText, px.width, px.height, {
                fontSizePx,
                fontFamily: pdfStyle?.fontFamily,
              })
            : null
          return (
            <div
              key={`${p.id}:${boxIndex}`}
              className={`${boxClass(p, selected, styled, exportMode, isImageContent(p, meta))}${styled && !styleText ? ' style-empty' : ''}`}
              style={{
                left: px.left,
                top: px.top,
                width: px.width,
                height: px.height,
              }}
              onMouseDown={(e) => {
                e.stopPropagation()
                select(p.id)
              }}
              title={
                fullText
                  ? `${fullText} ← ${p.span ? p.span.text : regionTitle(p)}`
                  : p.span
                    ? `${p.span.category}: ${p.span.text}`
                    : p.scope ? regionTitle(p) : 'manual redaction'
              }
            >
              {styleText && fitted && (
                <FittedLabel
                  text={styleText}
                  fontSize={fitted.fontSize}
                  fontFamily={fitted.fontFamily}
                  boxWidth={px.width}
                />
              )}
              {selected && !p.scope &&
                HANDLES.map((handle) => (
                  <div
                    key={handle}
                    className={`handle handle-${handle}`}
                    onMouseDown={(e) => {
                      e.stopPropagation()
                      e.preventDefault()
                      const { x, y } = localPoint(e)
                      beginDrag({
                        kind: 'resize',
                        proposalId: p.id,
                        boxIndex,
                        handle,
                        startX: x,
                        startY: y,
                        origin: boxToPixels(box, scale),
                        current: boxToPixels(box, scale),
                      })
                    }}
                  />
                ))}
            </div>
          )
        }),
      )}
      {/* Blackline signature: a change bar in the page's left gutter beside
          every finding, red while open, ink once accepted. Click selects. */}
      {pageProposals.map((p) =>
        p.boxes.map((box, boxIndex) => {
          if (box.page !== pageNo) return null
          const px = boxToPixels(box, scale)
          return (
            <span
              key={`bar:${p.id}:${boxIndex}`}
              className={`change-mark ${p.status === 'accepted' ? 'accepted' : 'proposed'}${p.id === selectedId ? ' selected' : ''}`}
              style={{ top: px.top, height: Math.max(px.height, 6) }}
              onMouseDown={(e) => {
                e.stopPropagation()
                select(p.id)
              }}
              aria-hidden="true"
            />
          )
        }),
      )}
      {drag?.kind === 'draw' && (
        <div
          className="redaction-box drawing"
          style={{
            left: drag.current.left,
            top: drag.current.top,
            width: drag.current.width,
            height: drag.current.height,
          }}
        />
      )}
    </div>
  )
})

function boxClass(
  p: Proposal,
  selected: boolean,
  styled: boolean,
  exportMode: string,
  imageContent: boolean,
): string {
  const status = p.status === 'accepted' ? 'accepted' : 'proposed'
  // A high-sensitivity box (checksummed ID / email / phone) gets a distinct
  // class so the reviewer can see at a glance which boxes are safe to bulk-
  // accept. `review` boxes (date_operative) are detected-but-not-auto-redacted.
  const sens = p.span?.sensitivity
  const sensClass = sens && sens !== 'medium' ? ` sensitivity-${sens}` : ''
  // Image content keeps the Label look even in Replace style; whole
  // pictures and pages stay a solid bar with the label centred on it.
  const styleClass = styled
    ? p.scope
      ? ' style-region'
      : exportMode === 'replace' && !imageContent
        ? ' style-replace'
        : ' style-label'
    : ''
  const regionClass = p.scope ? ' region' : ''
  return `redaction-box ${status}${sensClass}${styleClass}${regionClass}${selected ? ' selected' : ''}`
}

function computeRect(
  d: DragState, x: number, y: number, pageW: number, pageH: number,
): PixelRect {
  if (d.kind === 'draw') {
    return clampRect(dragToRect(d.startX, d.startY, x, y), pageW, pageH)
  }
  const o = d.origin!
  const dx = x - d.startX
  const dy = y - d.startY
  let { left, top } = o
  let right = o.left + o.width
  let bottom = o.top + o.height
  const h = d.handle!
  if (h.includes('w')) left += dx
  if (h.includes('e')) right += dx
  if (h.includes('n')) top += dy
  if (h.includes('s')) bottom += dy
  return clampRect(dragToRect(left, top, right, bottom), pageW, pageH)
}

/**
 * Substitute text inside a redaction box. Measures the rendered text and
 * condenses it horizontally when it is still wider than the box, so the full
 * string shows without covering the page's neighbouring words.
 */
function FittedLabel({
  text, fontSize, fontFamily, boxWidth,
}: { text: string; fontSize: number; fontFamily: string; boxWidth: number }) {
  const ref = useRef<HTMLSpanElement>(null)
  const [scaleX, setScaleX] = useState(1)
  useLayoutEffect(() => {
    const el = ref.current
    if (!el) return
    const natural = el.scrollWidth
    const room = Math.max(1, boxWidth - 2)
    setScaleX(natural > room ? Math.max(0.4, room / natural) : 1)
  }, [text, fontSize, fontFamily, boxWidth])
  return (
    <span
      ref={ref}
      className="box-style-label"
      aria-hidden="true"
      style={{
        fontSize: `${fontSize}px`,
        fontFamily,
        transform: scaleX < 1 ? `scaleX(${scaleX})` : undefined,
      }}
    >
      {text}
    </span>
  )
}
