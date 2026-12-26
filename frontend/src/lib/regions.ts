import type { DocumentMeta, ImageRegion, Proposal } from '../types'

/**
 * Pixels, not text: whole pictures and pages, OCR'd scans, text read from a
 * picture. Replace style never types a stand-in onto these — they keep the
 * Label-style alias (mirrors image_layer_ids in service.py).
 */
export function isImageContent(p: Proposal, meta: DocumentMeta | null): boolean {
  if (p.scope) return true
  if (p.span?.sources.includes('ocr')) return true
  const ocrPages = new Set((meta?.scanned_pages ?? []).filter((s) => s.ocr_used).map((s) => s.page))
  return p.boxes.some((b) => ocrPages.has(b.page))
}

/** True when this document has any picture or scan the Label rule applies to. */
export function hasImageContent(meta: DocumentMeta | null, imageCount: number, proposals: Proposal[]): boolean {
  return imageCount > 0
    || (meta?.scanned_pages ?? []).some((s) => s.ocr_used)
    || proposals.some((p) => isImageContent(p, meta))
}

/**
 * A picture that export stopped on needs a remembered "keep it": deleting the
 * change would only bring it back at the next export. A region the user added is
 * removed instead.
 */
export function canReject(p: Proposal): boolean {
  return p.span != null || (p.scope != null && p.status !== 'accepted')
}

/** Short sidebar / tooltip name for a proposal with no detected text. */
export function regionTitle(p: Proposal): string {
  if (p.scope === 'page') return `Whole page ${(p.boxes[0]?.page ?? 0) + 1}`
  if (p.scope === 'image') {
    if (p.part) return `Whole picture · ${p.part.split('/').pop()}`
    return `Whole picture (page ${(p.boxes[0]?.page ?? 0) + 1})`
  }
  return p.boxes[0] ? `manual box (page ${p.boxes[0].page + 1})` : 'manual box'
}

/** The accepted whole-image redaction already covering this picture, if any. */
export function regionFor(image: ImageRegion, proposals: Proposal[]): Proposal | undefined {
  return proposals.find((p) => {
    if (p.scope !== 'image' || p.status !== 'accepted') return false
    if (image.part) return p.part === image.part
    const b = p.boxes[0]
    return !!b && b.page === image.page
      && Math.abs(b.x0 - (image.x0 ?? 0)) < 0.5 && Math.abs(b.y0 - (image.y0 ?? 0)) < 0.5
      && Math.abs(b.x1 - (image.x1 ?? 0)) < 0.5 && Math.abs(b.y1 - (image.y1 ?? 0)) < 0.5
  })
}

/** The accepted whole-page redaction for this page, if any. */
export function pageRegionFor(page: number, proposals: Proposal[]): Proposal | undefined {
  return proposals.find((p) => p.scope === 'page' && p.status === 'accepted' && p.boxes[0]?.page === page)
}
