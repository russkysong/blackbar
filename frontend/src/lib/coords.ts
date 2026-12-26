// COORDINATE CONTRACT (see src/redactor/api/schemas.py):
// API rectangles are PDF points with TOP-LEFT origin and y growing DOWNWARD —
// the PyMuPDF convention. A PDF.js viewport at `scale` uses the same
// orientation in CSS pixels, so the conversion is a pure scale factor.

import type { RedactionBox } from '../types'

export interface PixelRect {
  left: number
  top: number
  width: number
  height: number
}

export function boxToPixels(box: RedactionBox, scale: number): PixelRect {
  return {
    left: box.x0 * scale,
    top: box.y0 * scale,
    width: (box.x1 - box.x0) * scale,
    height: (box.y1 - box.y0) * scale,
  }
}

export function pixelsToBox(page: number, rect: PixelRect, scale: number): RedactionBox {
  return {
    page,
    x0: rect.left / scale,
    y0: rect.top / scale,
    x1: (rect.left + rect.width) / scale,
    y1: (rect.top + rect.height) / scale,
  }
}

/** Normalize a drag (any two corners) into a non-negative rect. */
export function dragToRect(
  x0: number, y0: number, x1: number, y1: number,
): PixelRect {
  return {
    left: Math.min(x0, x1),
    top: Math.min(y0, y1),
    width: Math.abs(x1 - x0),
    height: Math.abs(y1 - y0),
  }
}

/** Clamp a pixel rect to page bounds. */
export function clampRect(rect: PixelRect, pageW: number, pageH: number): PixelRect {
  const left = Math.max(0, Math.min(rect.left, pageW))
  const top = Math.max(0, Math.min(rect.top, pageH))
  return {
    left,
    top,
    width: Math.min(rect.width, pageW - left),
    height: Math.min(rect.height, pageH - top),
  }
}
