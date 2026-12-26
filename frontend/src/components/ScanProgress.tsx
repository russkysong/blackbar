import { useEffect, useState } from 'react'
import { useStore, estimateDetectSeconds } from '../state/store'

function formatSeconds(total: number): string {
  const s = Math.max(0, Math.round(total))
  if (s < 60) return `${s}s`
  const m = Math.floor(s / 60)
  const r = s % 60
  return `${m}m ${r.toString().padStart(2, '0')}s`
}

/**
 * Full-workspace overlay while detection runs after upload (or re-detect).
 * Shows level, elapsed time, and a rough remaining estimate from page count.
 */
export function ScanProgress() {
  const detection = useStore((s) => s.detection)
  const meta = useStore((s) => s.meta)
  const startedAt = useStore((s) => s.detectionStartedAt)
  const storedEstimate = useStore((s) => s.detectionEstimateSec)
  const [now, setNow] = useState(() => Date.now())

  const running = detection?.status === 'running'
  const level = (detection?.active_level ?? detection?.level) === 'thorough' ? 'thorough' : 'standard'
  const estimate =
    storedEstimate ?? estimateDetectSeconds(meta?.page_count ?? 1, level)

  useEffect(() => {
    if (!running) return
    const id = window.setInterval(() => setNow(Date.now()), 250)
    return () => window.clearInterval(id)
  }, [running])

  if (!running || startedAt == null) return null

  const elapsed = (now - startedAt) / 1000
  const remaining = Math.max(0, estimate - elapsed)
  const pct = Math.min(92, Math.round((elapsed / estimate) * 100))

  let statusLine: string
  if (elapsed < 2) {
    statusLine = level === 'thorough' ? 'Starting thorough scan…' : 'Starting detectors…'
  } else if (remaining > 1) {
    statusLine = `About ${formatSeconds(remaining)} remaining`
  } else if (elapsed < estimate + 15) {
    statusLine = 'Almost done…'
  } else {
    statusLine = 'Still working — large or first-time model load can take longer'
  }

  const title =
    level === 'thorough' ? 'Scanning thoroughly' : 'Scanning document'
  const detail =
    level === 'thorough'
      ? 'Looking harder for names, IDs, and other sensitive text. May flag more noise — review carefully. Runs only on your machine.'
      : 'Looking for names, organizations, contacts, and other sensitive text. This runs only on your machine.'

  return (
    <div className="scan-overlay" role="status" aria-live="polite" aria-busy="true">
      <div className="scan-card">
        <div className="scan-spinner" aria-hidden="true" />
        <h2>{title}</h2>
        <p className="scan-level muted">
          {level === 'thorough' ? 'Thorough detection' : 'Standard detection'}
        </p>
        <p className="scan-detail">{detail}</p>
        <div className="scan-meter" aria-hidden="true">
          <div className="scan-meter-fill" style={{ width: `${pct}%` }} />
        </div>
        <div className="scan-times">
          <span>Elapsed {formatSeconds(elapsed)}</span>
          <span>{statusLine}</span>
        </div>
        <p className="scan-eta muted">
          Typical for {meta?.page_count ?? 1} page
          {(meta?.page_count ?? 1) === 1 ? '' : 's'}: about {formatSeconds(estimate)}
          {meta && meta.page_count > 20 ? ' (long documents take longer)' : ''}
        </p>
      </div>
    </div>
  )
}
