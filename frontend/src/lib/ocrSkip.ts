/** Copy for scanned pages that were not successfully OCR'd. */

export type OcrSkipReason = 'unavailable' | 'low_quality' | 'timeout' | 'error' | 'empty' | string | null | undefined

const OCR_LANG_STEPS =
  'Set REDACTOR_OCR_LANG to eng, kor, or auto, run `redactor doctor`, then restart the Blackbar app so config reloads.'

const PADDLE_STEPS =
  'For PaddleOCR: pip install -e \'.[ocr-paddle]\', set REDACTOR_OCR_BACKEND=paddle and an explicit ' +
  'REDACTOR_OCR_LANG (eng or kor), run `redactor doctor`, then restart. Auto language still needs tesseract.'

export function ocrSkipUserMessage(
  pageLabel: string,
  reason: OcrSkipReason,
  detectionDone: boolean,
): string {
  switch (reason) {
    case 'timeout':
      return (
        `Page ${pageLabel} OCR timed out. Text on that page was not indexed. ` +
        'Draw a manual box on remaining sensitive text, or acknowledge residual risk at export. ' +
        'Running Detect again will not help until the page is clearer or smaller. ' +
        OCR_LANG_STEPS
      )
    case 'low_quality':
      return (
        `Page ${pageLabel} OCR was too low quality to use. Text on that page was not indexed. ` +
        'Use a clearer scan, draw a manual box, or fix OCR language. ' +
        OCR_LANG_STEPS +
        ' Running Detect again on the same image will not create proposals for that page.'
      )
    case 'unavailable':
      return (
        `Page ${pageLabel} looks scanned and the local OCR engine is not available. ` +
        'Install tesseract (default) or paddleocr, run `redactor doctor`, then restart the app, then run Detect. ' +
        PADDLE_STEPS
      )
    case 'error':
      return (
        `Page ${pageLabel} OCR failed. Text on that page was not indexed. ` +
        'Draw a manual box or acknowledge residual risk at export. ' +
        OCR_LANG_STEPS
      )
    case 'empty':
      return (
        `Page ${pageLabel} OCR ran but found no words. Text on that page was not indexed. ` +
        'Draw a manual box on remaining sensitive text, or acknowledge residual risk at export. ' +
        'Running Detect again will not invent text from a blank or unreadable image. ' +
        OCR_LANG_STEPS
      )
    default:
      if (detectionDone) {
        return (
          `Page ${pageLabel} looks scanned and was not OCR'd. ` +
          'Draw a manual box on remaining sensitive text, or acknowledge the risk at export. ' +
          'Detect already ran; it will not invent text for this page. ' +
          OCR_LANG_STEPS
        )
      }
      return (
        `Page ${pageLabel} looks scanned (image-only) and has not been OCR'd yet — run ` +
        'Detect (requires a local OCR engine). Until then, text on that page is NOT detected ' +
        'or redacted automatically. Install tesseract or paddleocr, run `redactor doctor`, then restart.'
      )
  }
}

type GroupedSkipPage = {
  page: number
  ocr_skip_reason?: OcrSkipReason
}

export function pageRanges(pageNumbers: number[]): string {
  const sorted = [...new Set(pageNumbers)].sort((a, b) => a - b)
  if (sorted.length === 0) return ''
  const ranges: string[] = []
  let start = sorted[0]
  let prev = sorted[0]
  for (const value of sorted.slice(1)) {
    if (value === prev + 1) {
      prev = value
      continue
    }
    ranges.push(start === prev ? String(start) : `${start}–${prev}`)
    start = value
    prev = value
  }
  ranges.push(start === prev ? String(start) : `${start}–${prev}`)
  return ranges.join(', ')
}

export function ocrSkipGroupedMessages(
  pages: GroupedSkipPage[],
  detectionDone: boolean,
): string[] {
  const byReason = new Map<string, number[]>()
  for (const page of pages) {
    const reason = page.ocr_skip_reason ?? ''
    const list = byReason.get(reason) ?? []
    list.push(page.page + 1)
    byReason.set(reason, list)
  }
  return [...byReason.entries()].map(([reason, numbers]) => {
    const label = pageRanges(numbers)
    const text = ocrSkipUserMessage(label, reason || null, detectionDone)
    if (numbers.length === 1) return text
    return text
      .replace(/^Page /, 'Pages ')
      .replaceAll('that page', 'those pages')
      .replaceAll('this page', 'those pages')
  })
}

export function scannedExportNextStep(
  reasons: OcrSkipReason[],
): string {
  if (reasons.some((reason) => reason === 'timeout' || reason === 'low_quality' || reason === 'error' || reason === 'empty')) {
    return (
      'Draw manual boxes on the failed pages, or acknowledge residual risk below after confirming you reviewed every listed page. ' +
      'Detect already ran for those pages. ' +
      OCR_LANG_STEPS
    )
  }
  if (reasons.some((reason) => reason === 'unavailable')) {
    return (
      'Install Tesseract from the optional parts behind the green dot, then run Detect — or draw manual boxes / ' +
      'acknowledge residual risk below.'
    )
  }
  return (
    'Install a local OCR engine and re-detect, draw manual boxes on image-only pages, or acknowledge residual risk below. ' +
    'Run `redactor doctor`, then restart the app.'
  )
}

export function localOcrReady(tools: Record<string, boolean | undefined>): boolean {
  if (Object.prototype.hasOwnProperty.call(tools, 'ocr')) {
    return Boolean(tools.ocr)
  }
  return Boolean(tools.tesseract)
}
