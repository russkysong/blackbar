import { expect, it } from 'vitest'
import { localOcrReady, ocrSkipGroupedMessages, ocrSkipUserMessage, scannedExportNextStep } from './ocrSkip'
import { exportReadinessLines } from './exportReadiness'

it('does not tell the user to run Detect after a timeout', () => {
  const text = ocrSkipUserMessage('1', 'timeout', true)
  expect(text).toContain('timed out')
  expect(text).not.toMatch(/run Detect/i)
})

it('still asks to run Detect when tesseract is unavailable', () => {
  expect(ocrSkipUserMessage('2', 'unavailable', false)).toContain('then run Detect')
})

it('treats tools.ocr as the configured backend, not only tesseract', () => {
  expect(localOcrReady({ ocr: true, tesseract: false })).toBe(true)
  expect(localOcrReady({ ocr: false, tesseract: true })).toBe(false)
  expect(localOcrReady({ tesseract: true })).toBe(true)
})

it('does not tell the user to run Detect after empty OCR', () => {
  const text = ocrSkipUserMessage('1', 'empty', true)
  expect(text).toContain('no words')
  expect(text).not.toMatch(/run Detect/i)
})

it('points scanned export at manual boxes after empty OCR', () => {
  expect(scannedExportNextStep(['empty'])).toContain('Detect already ran')
  expect(scannedExportNextStep(['empty'])).not.toContain('re-detect')
})

it('collapses a contiguous run of low-quality OCR pages into one warning', () => {
  const pages = Array.from({ length: 16 }, (_, index) => ({
    page: index,
    ocr_skip_reason: 'low_quality' as const,
  }))
  const texts = ocrSkipGroupedMessages(pages, true)
  expect(texts).toHaveLength(1)
  expect(texts[0]).toMatch(/Pages 1–16/)
  expect(texts[0]).toMatch(/too low quality/)
  expect(texts[0]).toMatch(/those pages/)
  expect(texts[0]).not.toMatch(/that page/)
  expect(texts[0]).not.toMatch(/run Detect/i)
})

it('keeps different OCR skip reasons as separate warnings', () => {
  const texts = ocrSkipGroupedMessages(
    [
      { page: 0, ocr_skip_reason: 'timeout' },
      { page: 2, ocr_skip_reason: 'low_quality' },
      { page: 3, ocr_skip_reason: 'low_quality' },
    ],
    true,
  )
  expect(texts).toHaveLength(2)
  expect(texts.some((text) => /Page 1/.test(text) && /timed out/.test(text))).toBe(true)
  expect(texts.some((text) => /Pages 3–4/.test(text) && /too low quality/.test(text))).toBe(true)
})

it('names distinct export states', () => {
  expect(exportReadinessLines({
    detectionStatus: 'done', proposalCount: 0, accepted: 0, pending: 0,
    failedOcrPages: 0, verificationFailed: false, verified: false,
  })[0]).toContain('No detections')
  expect(exportReadinessLines({
    detectionStatus: 'done', proposalCount: 3, accepted: 0, pending: 2,
    failedOcrPages: 0, verificationFailed: false, verified: false,
  }).join(' ')).toContain('No accepted')
  expect(exportReadinessLines({
    detectionStatus: 'done', proposalCount: 3, accepted: 1, pending: 2,
    failedOcrPages: 1, verificationFailed: false, verified: false,
  }).join(' ')).toContain('unreviewed')
  expect(exportReadinessLines({
    detectionStatus: 'done', proposalCount: 1, accepted: 1, pending: 0,
    failedOcrPages: 0, verificationFailed: true, verified: false,
  })[0]).toContain('Verification failed')
  expect(exportReadinessLines({
    detectionStatus: 'done', proposalCount: 1, accepted: 1, pending: 0,
    failedOcrPages: 0, verificationFailed: false, verified: true,
  })[0]).toContain('PDF proof')
})

it('gives exact OCR language and doctor steps for low-quality skips', () => {
  const text = ocrSkipUserMessage('1', 'low_quality', true)
  expect(text).toContain('REDACTOR_OCR_LANG')
  expect(text).toContain('redactor doctor')
  expect(text).toContain('restart')
})

it('names Paddle config and restart for unavailable OCR', () => {
  const text = ocrSkipUserMessage('2', 'unavailable', false)
  expect(text).toContain('REDACTOR_OCR_BACKEND=paddle')
  expect(text).toContain('restart')
  expect(text).toContain('redactor doctor')
})
