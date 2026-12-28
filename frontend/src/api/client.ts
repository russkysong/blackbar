import type {
  ConfigResponse, DocumentResponse, ExportMode, ExportRefusal, ExportResponse,
  Health, ImageRegion, JobStatus, LeakResponse, PartStatus, Proposal, ProposalStatus, RedactionBox,
} from '../types'

const DEFAULT_BASE = '/api/v1'
const API_PARAM = 'bb_api'
const TOKEN_PARAM = 'bb_token'

export class ApiError extends Error {
  status: number
  refusal: ExportRefusal | null

  constructor(status: number, message: string, refusal: ExportRefusal | null = null) {
    super(message)
    this.status = status
    this.refusal = refusal
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let resp: Response
  try {
    resp = await fetch(`${launchApiBase()}${path}`, withAuth(init))
  } catch (e) {
    if (e instanceof TypeError) {
      throw new ApiError(0, 'Local Blackbar API is not reachable. Start it with redactor serve, then reload.')
    }
    throw e
  }
  if (!resp.ok) {
    let detail: unknown = resp.statusText
    try {
      detail = (await resp.json()).detail
    } catch { /* non-JSON error body */ }
    // Unified envelope: detail is { code, message, detail?, leaks?, ... }
    // Legacy: plain string detail (pre-envelope servers).
    if (typeof detail === 'object' && detail !== null && 'code' in detail) {
      const d = detail as Record<string, unknown>
      const message = String(d.message ?? d.detail ?? d.code ?? resp.statusText)
      const refusal: ExportRefusal = {
        code: String(d.code) as ExportRefusal['code'],
        detail: message,
        message,
        leaks: Array.isArray(d.leaks) ? (d.leaks as string[]) : [],
      }
      throw new ApiError(resp.status, message, refusal)
    }
    throw new ApiError(resp.status, String(detail))
  }
  return resp.json() as Promise<T>
}

function currentSearch(): string {
  if (typeof window === 'undefined') return ''
  return window.location.search
}

function currentHash(): string {
  if (typeof window === 'undefined') return ''
  return window.location.hash
}

function hashParams(hash: string): URLSearchParams {
  return new URLSearchParams(hash.replace(/^#/, ''))
}

const LOOPBACK_HOSTS = new Set(['127.0.0.1', 'localhost', '[::1]'])

// The desktop shell passes its backend as bb_api. The app sends the session
// token and document bytes to that address, so only a loopback http(s) URL
// ending in the API path is accepted; anything else falls back to same-origin.
function loopbackApiBase(value: string | null | undefined): string | null {
  if (!value) return null
  let url: URL
  try {
    url = new URL(value)
  } catch {
    return null
  }
  if (url.protocol !== 'http:' && url.protocol !== 'https:') return null
  if (!LOOPBACK_HOSTS.has(url.hostname)) return null
  if (url.username || url.password || url.search || url.hash) return null
  const path = url.pathname.replace(/\/$/, '')
  if (path !== DEFAULT_BASE) return null
  return `${url.origin}${path}`
}

export function apiBase(search = currentSearch(), hash = currentHash()): string {
  const configured = loopbackApiBase(
    new URLSearchParams(search).get(API_PARAM) ?? hashParams(hash).get(API_PARAM),
  )
  return configured ?? DEFAULT_BASE
}

export function backendUrl(url: string, base = launchApiBase()): string {
  if (base !== DEFAULT_BASE && url.startsWith(DEFAULT_BASE)) {
    return `${base}${url.slice(DEFAULT_BASE.length)}`
  }
  return url
}

export function appToken(search = currentSearch(), hash = currentHash()): string {
  return hashParams(hash).get(TOKEN_PARAM) ?? new URLSearchParams(search).get(TOKEN_PARAM) ?? ''
}

// The desktop shell passes bb_api and bb_token in the launch URL, and the app
// later writes the open document's id into the hash. Read both once at launch
// so that hash change cannot drop the token or the backend address.
let launch: { base: string, token: string } | null = null

function launchSettings(): { base: string, token: string } {
  launch ??= { base: apiBase(), token: appToken() }
  return launch
}

function launchApiBase(): string {
  return launchSettings().base
}

function launchToken(): string {
  return launchSettings().token
}

if (typeof window !== 'undefined') launchSettings()

function withAuth(init?: RequestInit): RequestInit | undefined {
  const token = launchToken()
  if (!token) return init
  const headers = new Headers(init?.headers)
  headers.set('x-blackbar-token', token)
  return { ...init, headers }
}

function withToken(url: string): string {
  const token = launchToken()
  url = backendUrl(url)
  if (!token) return url
  const sep = url.includes('?') ? '&' : '?'
  return `${url}${sep}${TOKEN_PARAM}=${encodeURIComponent(token)}`
}

function json(body: unknown): RequestInit {
  return {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  }
}

export const api = {
  fileUrl: (docId: string) => withToken(`${launchApiBase()}/documents/${docId}/file`),

  async upload(file: File): Promise<DocumentResponse> {
    const form = new FormData()
    form.append('file', file)
    return request(`/documents`, { method: 'POST', body: form })
  },

  getDocument: (docId: string) =>
    request<DocumentResponse>(`/documents/${docId}`),

  leaks: (docId: string) =>
    request<LeakResponse>(`/documents/${docId}/leaks`),

  deleteDocument: (docId: string) =>
    request<{ deleted: string }>(`/documents/${docId}`, { method: 'DELETE' }),

  startDetection: (docId: string, level: 'standard' | 'thorough' = 'standard') =>
    request<JobStatus>(`/documents/${docId}/detect`, json({ level })),

  search: (docId: string, q: string) =>
    request<{ query: string; matches: { start: number; end: number; page: number; snippet: string }[] }>(
      `/documents/${docId}/search?q=${encodeURIComponent(q)}`,
    ),

  redactText: (docId: string, text: string, replacement?: string) =>
    // proposals: created or changed (an open/rejected suggestion now accepted).
    // matched: occurrences in the document, including ones already redacted.
    request<{ proposals: Proposal[]; matched: number }>(
      `/documents/${docId}/redact-text`,
      json({ text, ...(replacement ? { replacement } : {}) }),
    ),

  getWatchlist: () => request<{ terms: string[] }>(`/watchlist`),

  putWatchlist: (terms: string[]) =>
    request<{ terms: string[] }>(`/watchlist`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ terms }),
    }),

  jobStatus: (docId: string) => request<JobStatus>(`/jobs/${docId}`),

  proposals: (docId: string) =>
    request<{ proposals: Proposal[] }>(`/documents/${docId}/proposals`),

  patchProposal: (docId: string, id: string, patch: { status?: ProposalStatus; boxes?: RedactionBox[]; replacement?: string }) =>
    request<Proposal>(`/documents/${docId}/proposals/${id}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(patch),
    }),

  patchProposalsBulk: (docId: string, ids: string[], status: ProposalStatus) =>
    request<{ proposals: Proposal[] }>(`/documents/${docId}/proposals`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ids, status }),
    }),

  deleteProposal: (docId: string, id: string) =>
    request<{ deleted: string }>(`/documents/${docId}/proposals/${id}`, { method: 'DELETE' }),

  addBox: (docId: string, box: RedactionBox) =>
    request<Proposal>(`/documents/${docId}/boxes`, json(box)),

  images: (docId: string) =>
    request<{ images: ImageRegion[] }>(`/documents/${docId}/images`),

  imageFileUrl: (docId: string, index: number) =>
    withToken(`${launchApiBase()}/documents/${docId}/images/${index}/file`),

  addRegion: (docId: string, region: { scope: 'page'; page: number } | { scope: 'image'; image: number }) =>
    request<Proposal>(`/documents/${docId}/regions`, json(region)),

  styleLabels: (docId: string, mode: ExportMode) =>
    request<{ mode: ExportMode; labels: Record<string, string> }>(
      `/documents/${docId}/style-labels?mode=${encodeURIComponent(mode)}`,
    ),

  makePreview: async (docId: string, mode: ExportMode) => {
    const result = await request<{ preview_url: string }>(`/documents/${docId}/preview`, json({ mode }))
    return { preview_url: withToken(result.preview_url) }
  },

  exportDocument: async (
    docId: string,
    acknowledgeScanned: boolean,
    mode: ExportMode,
    requireAllReviewed = true,
    flatten = false,
  ): Promise<ExportResponse> => {
    const result = await request<ExportResponse>(
      `/documents/${docId}/export`,
      json({
        acknowledge_scanned: acknowledgeScanned,
        mode,
        require_all_reviewed: requireAllReviewed,
        flatten,
      }),
    )
    return {
      ...result,
      redacted_url: withToken(result.redacted_url),
      manifest_url: withToken(result.manifest_url),
      receipt_url: result.receipt_url ? withToken(result.receipt_url) : undefined,
      legend_url: result.legend_url ? withToken(result.legend_url) : null,
      censored_url: result.censored_url ? withToken(result.censored_url) : null,
    }
  },

  getConfig: () => request<ConfigResponse>(`/config`),

  health: () => request<Health>(`/health`, { signal: AbortSignal.timeout(8000) }),

  parts: async () => (await request<{ parts: PartStatus[] }>(`/parts`)).parts,

  installPart: (name: string) => request<PartStatus>(`/parts/${name}/install`, { method: 'POST' }),

  cancelPart: (name: string) => request<PartStatus>(`/parts/${name}/cancel`, { method: 'POST' }),

  switchPart: (name: string, on: boolean) => request<PartStatus>(`/parts/${name}/switch`, json({ on })),
}
