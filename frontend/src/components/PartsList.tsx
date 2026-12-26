import { useState } from 'react'
import { isBusy, useSystem } from '../state/system'
import type { PartStatus } from '../types'
import { PartAction } from './PartAction'

const FIRST_ROWS = 3
const STATE_LABEL: Record<PartStatus['state'], string> = {
  installed: 'Installed',
  off: 'Off',
  missing: 'Not installed',
  downloading: 'Downloading',
  installing: 'Installing',
}

export function PartsList({ onClose }: { onClose?: () => void }) {
  const parts = useSystem((s) => s.parts)
  const refused = useSystem((s) => s.refused)
  const [showAll, setShowAll] = useState(false)
  if (!parts) return null

  const here = parts.filter((p) => p.state === 'installed' || p.state === 'off').length
  const rows = parts.filter((p, i) => showAll || i < FIRST_ROWS || isBusy(p) || p.error)

  return (
    <section className="parts" aria-label="Optional parts">
      <div className="parts-head">
        <h3>Optional parts · {here} of {parts.length} installed</h3>
        {onClose && (
          <button type="button" className="mini" onClick={onClose} title="You can always find this list behind the green dot">
            Hide
          </button>
        )}
      </div>
      <ul>
        {rows.map((part) => {
          const problem = part.error || refused[part.name]
          return (
            <li key={part.name} className="part">
              <div className="part-text">
                <a href={part.link} target="_blank" rel="noreferrer">{part.title}</a>
                <span className={`part-state ${part.state}`}>{STATE_LABEL[part.state]}</span>
                <p>{part.line}</p>
                {part.note && <p className="part-note">{part.note}</p>}
                {problem && <p className="part-problem" role="alert">{problem}</p>}
              </div>
              <PartAction part={part} />
            </li>
          )
        })}
      </ul>
      {parts.length > FIRST_ROWS && (
        <button type="button" className="parts-more" onClick={() => setShowAll((v) => !v)} aria-expanded={showAll}>
          {showAll ? 'Show fewer' : `Show all ${parts.length}`}
        </button>
      )}
      <p className="parts-foot">
        Blackbar stays on this computer. Install downloads that one part and nothing else. No document is ever sent.
      </p>
    </section>
  )
}
