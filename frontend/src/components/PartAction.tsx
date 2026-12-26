import { megabytes, progressText } from '../lib/size'
import { useSystem } from '../state/system'
import type { PartStatus } from '../types'

/** The one button for a part, or its progress while it installs. */
export function PartAction({ part, primary = false }: { part: PartStatus; primary?: boolean }) {
  const { install, cancel, turn } = useSystem.getState()
  const kind = primary ? 'primary part-button' : 'part-button'

  if (part.state === 'downloading' || part.state === 'installing') {
    const total = part.size ?? 0
    const installing = part.state === 'installing'
    return (
      <div className="part-progress">
        <progress max={total || 1} value={installing ? undefined : part.done} aria-label={`${part.title} download`} />
        <span>{installing ? 'Installing…' : progressText(part.done, total)}</span>
        <button type="button" className="part-button" onClick={() => void cancel(part.name)}>Cancel</button>
      </div>
    )
  }
  if (part.state === 'missing') {
    if (part.size === null) {
      return (
        <a className={`button ${kind}`} href={part.official_download} target="_blank" rel="noreferrer">
          Open download page
        </a>
      )
    }
    return (
      <button type="button" className={kind} onClick={() => void install(part.name)}>
        {part.error ? 'Try again' : `Install · ${megabytes(part.size)}`}
      </button>
    )
  }
  if (part.can_turn_on) {
    return <button type="button" className={kind} onClick={() => void turn(part.name, true)}>Turn on</button>
  }
  if (part.can_turn_off) {
    return <button type="button" className={kind} onClick={() => void turn(part.name, false)}>Turn off</button>
  }
  return null
}
