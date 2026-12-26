import { useCallback, useState } from 'react'
import type { DragEvent } from 'react'
import { useStore } from '../state/store'
import { useSystem } from '../state/system'
import { IconLock } from './icons'
import { PartsList } from './PartsList'
import { StatusChip } from './StatusChip'
import { SystemBanners } from './SystemBanners'

const PARTS_HIDDEN_KEY = 'blackbar.partsListHidden'

function partsHidden(): boolean {
  try {
    return window.localStorage.getItem(PARTS_HIDDEN_KEY) === '1'
  } catch {
    return false
  }
}

export function UploadScreen() {
  const uploadDocument = useStore((s) => s.uploadDocument)
  const busy = useStore((s) => s.busy)
  const error = useStore((s) => s.error)
  const [dragOver, setDragOver] = useState(false)
  const [showParts, setShowParts] = useState(() => !partsHidden())
  const waiting = useStore((s) => s.waitingFile !== null)
  const stopped = useSystem((s) => s.link === 'stopped')

  const onDrop = useCallback(
    (e: DragEvent) => {
      e.preventDefault()
      setDragOver(false)
      if (busy) return
      const file = e.dataTransfer.files[0]
      if (file) uploadDocument(file)
    },
    [uploadDocument, busy],
  )

  const openPicker = () => document.getElementById('bb-file-input')?.click()

  const hideParts = () => {
    try {
      window.localStorage.setItem(PARTS_HIDDEN_KEY, '1')
    } catch { /* hidden for this visit only */ }
    setShowParts(false)
  }

  return (
    <main className="upload-screen">
      <header className="upload-header">
        <h1 className="upload-brand" aria-label="Blackbar">
          <img className="upload-mark" src="/favicon.svg" alt="" width={40} height={40} />
          Blackbar
        </h1>
        <div className="header-chips">
          <StatusChip />
          <span className="badge ok"><IconLock size={13} />Local only</span>
        </div>
      </header>
      <SystemBanners />
      <section className="upload-content" aria-labelledby="upload-title">
        <div className="upload-intro">
          <h2 id="upload-title">Start with a confidential file.</h2>
          <p className="tagline">Drop a confidential file to redact. Nothing leaves this machine.</p>
        </div>
        <button
          type="button"
          className={`dropzone${dragOver ? ' over' : ''}`}
          disabled={!!busy}
          aria-busy={!!busy}
          aria-label="Choose a confidential file to redact"
          onDragOver={(e) => {
            e.preventDefault()
            if (!busy) setDragOver(true)
          }}
          onDragLeave={() => setDragOver(false)}
          onDrop={onDrop}
          onClick={openPicker}
        >
          <svg className="upload-file-icon" width="44" height="54" viewBox="0 0 36 44" fill="none" aria-hidden="true">
            <path d="M5 1h17l9 9v33H5zM22 1v10h9" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" />
            <path d="M11 19h14M11 32h10" stroke="currentColor" strokeWidth="1.5" />
            <path d="M11 23h15v5H11z" fill="currentColor" />
            <path className="redline-bar" d="M8 22v7" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
          </svg>
          <span className="dropzone-title">{busy ? 'Opening your document…' : 'Drop your file here'}</span>
          <span className="dropzone-formats">PDF, Word, Hangul, PowerPoint, Excel, HTML, Markdown, or image</span>
          <span className="button primary" aria-hidden="true">
            {busy ? 'Please wait…' : 'Choose file'}
          </span>
        </button>
        <input
          id="bb-file-input"
          type="file"
          accept="application/pdf,.doc,.docx,.hwp,.hwpx,.pptx,.xlsx,.html,.htm,.md,.markdown,image/*"
          hidden
          disabled={!!busy}
          onChange={(e) => {
            const file = e.target.files?.[0]
            if (file) uploadDocument(file)
            e.currentTarget.value = ''
          }}
        />
        {busy && (
          <p className="busy" aria-live="polite">
            {busy}
          </p>
        )}
        {error && !stopped && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        {showParts && !waiting && <PartsList onClose={hideParts} />}
        <ol className="upload-steps" aria-label="Redaction workflow">
          <li><strong>Detect</strong><span>Local detection suggests sensitive text.</span></li>
          <li><strong>Review</strong><span>Accept or reject each suggestion.</span></li>
          <li><strong>Export</strong><span>Verify accepted redactions and save.</span></li>
        </ol>
      </section>
    </main>
  )
}
