/** Counsel-facing export states. Keep private audit files out of this copy. */

export type ExportReadinessInput = {
  detectionStatus?: string | null
  proposalCount: number
  accepted: number
  pending: number
  failedOcrPages: number
  verificationFailed: boolean
  verified: boolean
}

export function exportReadinessLines(input: ExportReadinessInput): string[] {
  if (input.verified) {
    return ['Verified export is ready. Prefer the redacted PDF proof for sharing; keep the manifest and legend private.']
  }
  if (input.verificationFailed) {
    return ['Verification failed. Adjust accepted boxes, re-run Preview, then export again. An incomplete file is not a successful receipt.']
  }
  const lines: string[] = []
  if (input.detectionStatus === 'done' && input.proposalCount === 0) {
    lines.push('No detections. Add a missed item with a manual box, or use “Redact every occurrence of…” in the sidebar.')
  } else if (input.accepted === 0) {
    lines.push('No accepted redactions yet. Accept at least one item before export. An unchanged document is not sanitized.')
  }
  if (input.pending > 0) {
    lines.push(
      `${input.pending} proposal${input.pending === 1 ? '' : 's'} still unreviewed. Accept, reject, or allow incomplete review below.`,
    )
  }
  if (input.failedOcrPages > 0) {
    lines.push('Some image-only pages were not OCR’d. Draw a manual box on those pages, or acknowledge residual risk at export.')
  }
  return lines
}
