import { expect, it } from 'vitest'
import { koreanCheckNeed, legacyFormatNeed, userFacingApiError } from './uploadError'

it('does not show native-backend jargon for omitted embedded visuals', () => {
  const raw =
    'No PDF proof backend succeeded. native: native proof omits 1 embedded visual(s); a layout engine is required for this file'
  const text = userFacingApiError(raw)
  expect(text).toMatch(/pictures that the local PDF proof cannot keep/i)
  expect(text).not.toMatch(/backend/i)
  expect(text).not.toMatch(/native proof omits/i)
})

it('passes through unrelated errors', () => {
  expect(userFacingApiError('verification failed')).toBe('verification failed')
})

it('does not show tesseract jargon for Korean proof validation', () => {
  const raw =
    "Korean proof validation could not run safely: OCR quality is too low to detect safely (language kor, median confidence 45%). Choose the correct OCR language or use a clearer scan. No automatic proposals were created."
  const text = userFacingApiError(raw)
  expect(text).toMatch(/Korean text/i)
  expect(text).toMatch(/PDF proof/i)
  expect(text).not.toMatch(/median confidence/i)
  expect(text).not.toMatch(/language kor/i)
  expect(text).not.toMatch(/tesseract/i)
})

it('does not show sandbox crash jargon for legacy Word files', () => {
  const raw =
    'LibreOffice cannot run inside this macOS sandbox; converting would crash LibreOffice.app and show a system crash dialog. Run outside the sandbox to convert Office documents.'
  const text = userFacingApiError(raw)
  expect(text).toMatch(/\.doc/i)
  expect(text).not.toMatch(/sandbox/i)
  expect(text).not.toMatch(/crash dialog/i)
})

it('does not show backend jargon when a native HTML proof drops source text', () => {
  const raw = 'No PDF proof backend succeeded. native: proof omitted source text'
  const text = userFacingApiError(raw)
  expect(text).toMatch(/PDF proof/i)
  expect(text).not.toMatch(/omitted source text/i)
  expect(text).not.toMatch(/backend/i)
})

it('names the part an older file needs', () => {
  const none = { libreoffice: false, hwp: false }
  expect(legacyFormatNeed('Contract.DOC', none)).toMatchObject({ part: 'libreoffice', kind: 'an older Word file' })
  expect(legacyFormatNeed('Contract.doc', none)?.instead).toMatch(/\.docx or PDF/)
  expect(legacyFormatNeed('계약서.hwp', none)).toMatchObject({ part: 'hwpforge', kind: 'a Hangul file' })
  expect(legacyFormatNeed('계약서.hwp', { libreoffice: false, hwp: true })).toBeNull()
  expect(legacyFormatNeed('a.doc', { libreoffice: false, hwp: true })?.part).toBe('libreoffice')
  expect(legacyFormatNeed('a.doc', { libreoffice: true })).toBeNull()
  for (const name of ['a.hwpx', 'a.docx', 'doc', 'a.pdf']) expect(legacyFormatNeed(name, none)).toBeNull()
})

it('offers Tesseract when a Korean file could not be checked without it', () => {
  const raw =
    'Korean proof validation could not run safely: tesseract not found. Install it (brew install tesseract) or set REDACTOR_TESSERACT_BIN to the full path.'
  expect(koreanCheckNeed(raw)?.part).toBe('tesseract')
  expect(koreanCheckNeed('Korean proof validation could not run safely: OCR quality is too low')).toBeNull()
  expect(koreanCheckNeed('tesseract not found')).toBeNull()
})
