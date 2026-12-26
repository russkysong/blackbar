/** Fallback when PDF.js style for the span is unknown. */
export const OVERLAY_BODY_FONT =
  '"Times New Roman", Times, Batang, "Nanum Myeongjo", "Noto Serif KR", serif'

const MIN_FONT_PX = 6
/** Shrink at most this far before condensing horizontally instead. */
const MIN_SHRINK = 0.82
/** Horizontal condensing floor; below this the text is still drawn, never cut. */
const MIN_SCALE_X = 0.45
const PAD = 2

let measureCtx: CanvasRenderingContext2D | null = null

function ctx(): CanvasRenderingContext2D | null {
  if (measureCtx) return measureCtx
  if (typeof document === 'undefined') return null
  const canvas = document.createElement('canvas')
  measureCtx = canvas.getContext('2d')
  return measureCtx
}

export function measureWidth(text: string, fontSize: number, fontFamily: string): number {
  const c = ctx()
  if (!c) return text.length * fontSize * 0.55
  c.font = `400 ${fontSize}px ${fontFamily}`
  return c.measureText(text).width
}

export function preferredFontSize(boxHeightPx: number, fontSizePx?: number): number {
  return fontSizePx && fontSizePx > 0
    ? fontSizePx
    : Math.max(7, Math.min(16, boxHeightPx * 0.78))
}

/**
 * Lay out substitute text inside a redaction box.
 *
 * The cover never grows past the original box: a wider cover would hide the
 * neighbouring words of the page. Longer substitutes first shrink slightly
 * (down to MIN_SHRINK of the page's size), then condense horizontally with
 * `scaleX`. The full string is always drawn; nothing is ellipsized.
 */
export function fitOverlayText(
  text: string,
  boxWidthPx: number,
  boxHeightPx: number,
  opts?: { fontSizePx?: number; fontFamily?: string },
): { fontSize: number; width: number; fontFamily: string; scaleX: number } {
  const fontFamily = opts?.fontFamily || OVERLAY_BODY_FONT
  const preferred = preferredFontSize(boxHeightPx, opts?.fontSizePx)
  // Canvas measurement can run a few percent narrower than the rendered
  // glyphs, so keep a small safety margin inside the box.
  const room = Math.max(1, (boxWidthPx - PAD) * 0.95)

  const atPreferred = measureWidth(text, preferred, fontFamily)
  if (atPreferred <= room) {
    return { fontSize: preferred, width: boxWidthPx, fontFamily, scaleX: 1 }
  }

  const floor = Math.max(MIN_FONT_PX, preferred * MIN_SHRINK)
  // Width scales linearly with size, so the fitting size is direct.
  const fitting = preferred * (room / atPreferred)
  if (fitting >= floor) {
    return { fontSize: fitting, width: boxWidthPx, fontFamily, scaleX: 1 }
  }

  const atFloor = measureWidth(text, floor, fontFamily)
  const scaleX = Math.max(MIN_SCALE_X, Math.min(1, room / atFloor))
  return { fontSize: floor, width: boxWidthPx, fontFamily, scaleX }
}

/**
 * Split a substitute across the boxes of a wrapped span (one box per line),
 * greedily by words at the page's font size. The last box takes whatever is
 * left, so no word is dropped; boxes beyond the words stay empty.
 */
export function splitAcrossBoxes(
  text: string,
  boxWidthsPx: number[],
  fontSizePx: number,
  fontFamily: string = OVERLAY_BODY_FONT,
): string[] {
  if (boxWidthsPx.length <= 1) return [text]
  const words = text.split(/\s+/).filter(Boolean)
  const out: string[] = []
  let i = 0
  for (let b = 0; b < boxWidthsPx.length; b++) {
    if (b === boxWidthsPx.length - 1) {
      out.push(words.slice(i).join(' '))
      break
    }
    const room = Math.max(1, boxWidthsPx[b] - PAD)
    let line = ''
    const boxesAfter = boxWidthsPx.length - 1 - b
    while (i < words.length) {
      // Leave at least one word for each later box, so no line is left blank.
      if (line && words.length - i <= boxesAfter) break
      const next = line ? `${line} ${words[i]}` : words[i]
      if (line && measureWidth(next, fontSizePx, fontFamily) > room) break
      line = next
      i++
      if (measureWidth(line, fontSizePx, fontFamily) > room) break
    }
    out.push(line)
  }
  return out
}
