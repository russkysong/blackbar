/** Counsel-facing API errors. Keep backend leak/completeness strings in tests; do not show them here. */

export interface FileNeed {
  /** The optional part that opens this file. */
  part: 'hwpforge' | 'libreoffice' | 'tesseract'
  kind: string
  instead: string
}

/** What opening this older file still needs on this computer; null when nothing is missing. */
export function legacyFormatNeed(fileName: string, tools: Record<string, boolean>): FileNeed | null {
  if (tools.libreoffice) return null
  if (/\.doc$/i.test(fileName)) {
    return { part: 'libreoffice', kind: 'an older Word file', instead: 'Or save it as .docx or PDF in Word.' }
  }
  if (/\.hwp$/i.test(fileName) && !tools.hwp) {
    return { part: 'hwpforge', kind: 'a Hangul file', instead: 'Or save it as .hwpx or PDF in Hancom Office.' }
  }
  return null
}

/** Blackbar checks Korean text on the drawn page by reading it back, which takes Tesseract. */
export function koreanCheckNeed(message: string): FileNeed | null {
  if (!/korean proof validation.*tesseract not found/is.test(message)) return null
  return {
    part: 'tesseract',
    kind: 'a file with Korean text',
    instead: 'Or export it as PDF from the original app.',
  }
}

export function userFacingApiError(message: string): string {
  const lower = message.toLowerCase()
  if (lower.includes('embedded visual')) {
    return (
      'This file includes pictures that the local PDF proof cannot keep, so Blackbar refused it rather than drop those visuals. ' +
      'Export a PDF from the original app and drop that instead.'
    )
  }
  if (lower.includes('korean proof validation') || lower.includes('korean text could not be verified')) {
    return (
      'Blackbar could not confirm that the Korean text is visible in the PDF proof, so it refused the file. ' +
      'Export a PDF from the original app and drop that instead.'
    )
  }
  if (lower.includes('macos sandbox') || lower.includes('libreoffice cannot run')) {
    return (
      'Blackbar cannot convert this .doc file on this Mac. ' +
      'Save it as .docx or PDF in Word, then drop that file.'
    )
  }
  if (lower.includes('no pdf proof backend succeeded')) {
    return (
      'Blackbar could not build a PDF proof of this file on this machine. ' +
      'Export a PDF from the original app and drop that instead.'
    )
  }
  return message
}
