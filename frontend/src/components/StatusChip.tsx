import { useEffect, useRef, useState } from 'react'
import { useStore } from '../state/store'
import { useSystem } from '../state/system'
import { PartsList } from './PartsList'

export function StatusChip() {
  const link = useSystem((s) => s.link)
  const address = useStore((s) => s.config?.address)
  const [open, setOpen] = useState(false)
  const wrap = useRef<HTMLDivElement>(null)

  useEffect(() => {
    if (!open) return
    void useSystem.getState().loadParts()
    const away = (e: Event) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !wrap.current?.contains(e.target as Node)) setOpen(false)
    }
    window.addEventListener('pointerdown', away)
    window.addEventListener('keydown', away)
    return () => {
      window.removeEventListener('pointerdown', away)
      window.removeEventListener('keydown', away)
    }
  }, [open])

  const stopped = link === 'stopped'
  const label = stopped ? 'Stopped' : link === 'running' ? 'Running on this computer' : 'Starting'

  return (
    <div className="status-wrap" ref={wrap}>
      <button
        type="button"
        className={`chip status-chip ${link}`}
        aria-expanded={open}
        aria-controls="status-card"
        aria-label={label}
        onClick={() => setOpen((v) => !v)}
      >
        <span className="status-dot" aria-hidden="true" />
        <span className="status-label">{label}</span>
      </button>
      {open && (
        <div id="status-card" className="status-card" role="region" aria-label="Blackbar status">
          <p className="status-title">
            <span className={`status-dot ${link}`} aria-hidden="true" />
            {stopped ? 'Blackbar has stopped' : 'Blackbar is running'}
          </p>
          {stopped ? (
            <p>Start it again with <code>redactor serve</code>.</p>
          ) : (
            <>
              <p>
                {address && !address.this_computer_only
                  ? 'Other computers on your network can open it too'
                  : 'On this computer only'} · {address?.host ?? window.location.host}
              </p>
              {address?.usual_port_taken && <p>Its usual address was taken by another program.</p>}
              <p>To stop it, close the Terminal window.</p>
              <PartsList />
            </>
          )}
        </div>
      )}
    </div>
  )
}
