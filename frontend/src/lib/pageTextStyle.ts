/** CSS font stack that approximates a PDF.js fontName for overlay substitutes. */
export function cssFontForPdfFont(fontName: string | undefined): string {
  const raw = (fontName || '').replace(/^([A-Z]{6}\+)/, '')
  const lower = raw.toLowerCase()
  if (/batang|myungjo|nanummyeongjo|serif|times|georgia|palatino|garamond|cambria|noto.?serif/.test(lower)) {
    return '"Times New Roman", Times, Batang, "Nanum Myeongjo", "Noto Serif KR", serif'
  }
  if (/gothic|dotum|gulim|malgun|apple.?sd|noto.?sans|arial|helvetica|calibri|verdana|tahoma|sans/.test(lower)) {
    return 'Helvetica, Arial, "Apple SD Gothic Neo", "Malgun Gothic", "Noto Sans KR", sans-serif'
  }
  // Default: many Two Column / Office proofs use a serif body for contracts.
  return '"Times New Roman", Times, Batang, "Nanum Myeongjo", serif'
}

export type PageTextRun = {
  /** PDF points, top-left origin (same as redaction boxes). */
  x0: number
  y0: number
  x1: number
  y1: number
  fontSizePt: number
  fontFamily: string
}

/**
 * Build style samples from PDF.js getTextContent items for one page.
 * `pageHeightPt` is the unscaled page height in PDF points.
 */
export function textRunsFromPdfContent(
  items: Array<{ str?: string; transform?: number[]; fontName?: string; width?: number; height?: number }>,
  pageHeightPt: number,
  styles?: Record<string, { fontFamily?: string }>,
): PageTextRun[] {
  const runs: PageTextRun[] = []
  for (const item of items) {
    if (!item.str?.trim() || !item.transform || item.transform.length < 6) continue
    const [a, b, c, d, e, f] = item.transform
    const fontSizePt = Math.max(Math.hypot(a, b), Math.hypot(c, d), item.height || 0)
    if (fontSizePt < 1) continue
    const width = item.width && item.width > 0 ? item.width : Math.max(fontSizePt * item.str.length * 0.5, fontSizePt)
    const height = fontSizePt
    // PDF.js text baseline is bottom-left; boxes use top-left y-down.
    const x0 = e
    const y1 = pageHeightPt - f
    const y0 = y1 - height
    const x1 = x0 + width
    const styleFamily = item.fontName ? styles?.[item.fontName]?.fontFamily : undefined
    runs.push({
      x0,
      y0,
      x1,
      y1,
      fontSizePt,
      fontFamily: styleFamily?.trim()
        ? `${styleFamily}, ${cssFontForPdfFont(item.fontName)}`
        : cssFontForPdfFont(item.fontName),
    })
  }
  return runs
}

/** Best overlapping text run for a redaction box (PDF-point coords). */
export function styleForBox(
  box: { x0: number; y0: number; x1: number; y1: number },
  runs: PageTextRun[],
): { fontFamily: string; fontSizePt: number } | null {
  let best: PageTextRun | null = null
  let bestArea = 0
  const bw = Math.max(0, box.x1 - box.x0)
  const bh = Math.max(0, box.y1 - box.y0)
  if (bw <= 0 || bh <= 0) return null
  for (const run of runs) {
    const ix0 = Math.max(box.x0, run.x0)
    const iy0 = Math.max(box.y0, run.y0)
    const ix1 = Math.min(box.x1, run.x1)
    const iy1 = Math.min(box.y1, run.y1)
    const area = Math.max(0, ix1 - ix0) * Math.max(0, iy1 - iy0)
    if (area > bestArea) {
      bestArea = area
      best = run
    }
  }
  if (!best || bestArea < bw * bh * 0.05) {
    // Prefer nearest by vertical center when overlap is weak (thin boxes).
    const midY = (box.y0 + box.y1) / 2
    const midX = (box.x0 + box.x1) / 2
    let nearest: PageTextRun | null = null
    let dist = Infinity
    for (const run of runs) {
      const ry = (run.y0 + run.y1) / 2
      const rx = (run.x0 + run.x1) / 2
      const d = Math.abs(ry - midY) * 3 + Math.abs(rx - midX)
      if (d < dist) {
        dist = d
        nearest = run
      }
    }
    best = nearest
  }
  if (!best) return null
  return { fontFamily: best.fontFamily, fontSizePt: best.fontSizePt }
}
