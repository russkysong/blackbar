// Mirrors src/redactor/api/schemas.py and models.py.

export type Category =
  | 'person' | 'org' | 'address' | 'phone' | 'email'
  | 'amount' | 'date' | 'date_operative' | 'id' | 'ssn' | 'credit_card' | 'bank'
  | 'gov_id' | 'ip' | 'url' | 'crypto' | 'jurisdiction' | 'other'

export type ProposalStatus = 'proposed' | 'accepted' | 'rejected'

export type Sensitivity = 'high' | 'medium' | 'low' | 'review'

// COORDINATE CONTRACT: PDF points, top-left origin, y-down (PyMuPDF).
// Conversion to canvas pixels is a pure scale factor — see lib/coords.ts.
export interface RedactionBox {
  page: number
  x0: number
  y0: number
  x1: number
  y1: number
}

export interface TextSpan {
  start: number
  end: number
  text: string
  category: Category
  confidence: number
  sources: string[]
  sensitivity: Sensitivity
}

export type ExportMode = 'box' | 'label' | 'replace'

export interface Proposal {
  id: string
  span: TextSpan | null
  boxes: RedactionBox[]
  status: ProposalStatus
  replacement: string | null
  /** Whole-region redaction: one whole picture, or one whole PDF page. */
  scope?: 'image' | 'page' | null
  /** Office files: the picture's media part (it has no review-PDF box). */
  part?: string | null
}

/** A picture a whole-image redaction can target (GET /documents/{id}/images). */
export interface ImageRegion {
  index: number
  /** PDF: page and rectangle in PDF points. */
  page?: number | null
  x0?: number | null
  y0?: number | null
  x1?: number | null
  y1?: number | null
  /** Office: media part and pixel size. */
  part?: string | null
  width?: number | null
  height?: number | null
}

export interface ScannedPage {
  page: number
  extractable_chars: number
  ocr_used: boolean
  ocr_skip_reason?: string | null
  /** Places on a page that was read where the text is doubtful or was not read. */
  unsure_boxes?: RedactionBox[]
}

export interface DocumentMeta {
  id: string
  filename: string
  page_count: number
  page_sizes: [number, number][]
  sha256: string
  scanned_pages: ScannedPage[]
  kind: 'pdf' | 'docx' | 'pptx' | 'xlsx' | 'hwpx' | 'html' | 'md'
  /** X-ray leak scan: the uploaded source had text hidden under opaque fills. */
  source_had_covered_text?: boolean
}

export interface LeakItem {
  page: number
  text: string
  bbox: [number, number, number, number]
}

export interface LeakResponse {
  doc_id: string
  source_had_covered_text: boolean
  leaks: LeakItem[]
}

export type DetectionLevel = 'standard' | 'thorough'

export interface DetectionState {
  status: 'idle' | 'running' | 'done' | 'error'
  /** @deprecated Always 0 — detection is indeterminate. */
  done_chunks: number
  /** @deprecated Always 0 — detection is indeterminate. */
  total_chunks: number
  warnings: string[]
  error: string | null
  mode?: string | null
  /** Counsel-facing level: standard (default) | thorough */
  level?: DetectionLevel | string | null
  active_level?: DetectionLevel | string | null
}

export interface DocumentResponse {
  meta: DocumentMeta
  detection: DetectionState
  proposal_count: number
  exported: boolean
}

export interface JobStatus {
  doc_id: string
  status: string
  /** @deprecated Always 0 — detection is indeterminate. */
  done_chunks: number
  /** @deprecated Always 0 — detection is indeterminate. */
  total_chunks: number
  warnings: string[]
  error: string | null
  proposal_count: number
}

export interface ExportResponse {
  extraction_safe: boolean
  redacted_url: string
  manifest_url: string
  receipt_url?: string
  legend_url: string | null
  censored_url: string | null
}

export interface ExportRefusal {
  code:
    | 'no_redactions'
    | 'scanned_pages'
    | 'verification_failed'
    | 'replacement_collision'
    | 'review_incomplete'
    | 'unreviewed_text'
    | 'cut_letters'
    | string
  /** Human message (same as message; kept for older UI code). */
  detail: string
  /** Preferred human message from the unified envelope. */
  message?: string
  leaks: string[]
}

export interface ConfigResponse {
  tools: Record<string, boolean>
  address?: { host: string; this_computer_only: boolean; usual_port_taken: boolean } | null
}

export type StartupStage = 'detection' | 'parts' | 'ready'

export interface Health {
  app: string
  instance: string
  stage: StartupStage
}

export interface PartStatus {
  name: string
  title: string
  line: string
  link: string
  state: 'installed' | 'off' | 'missing' | 'downloading' | 'installing'
  /** Bytes to download; null when Blackbar cannot install it on this computer. */
  size: number | null
  done: number
  official_download: string
  note: string
  error: string
  can_turn_on: boolean
  can_turn_off: boolean
}
