import { useSystem } from '../state/system'
import type { StartupStage } from '../types'
import { IconLock } from './icons'

const STEPS: { stage: StartupStage | null; label: string }[] = [
  { stage: null, label: 'Started on this computer' },
  { stage: 'detection', label: 'Loading detection' },
  { stage: 'parts', label: 'Checking optional parts' },
]

export function GettingReady() {
  const stage = useSystem((s) => s.stage)
  const current = STEPS.findIndex((step) => step.stage === stage)

  return (
    <main className="upload-screen">
      <header className="upload-header">
        <h1 className="upload-brand" aria-label="Blackbar">
          <img className="upload-mark" src="/favicon.svg" alt="" width={40} height={40} />
          Blackbar
        </h1>
        <div className="header-chips">
          <span className="chip status-chip starting"><span className="status-dot" aria-hidden="true" />Starting</span>
          <span className="badge ok"><IconLock size={13} />Local only</span>
        </div>
      </header>
      <section className="getting-ready" aria-live="polite">
        <h2>Getting Blackbar ready…</h2>
        <progress max={STEPS.length} value={current} aria-label="Getting ready" />
        <ol>
          {STEPS.map((step, i) => (
            <li key={step.label} className={i < current ? 'done' : i === current ? 'now' : ''}>
              <span aria-hidden="true">{i < current ? '✓' : '•'}</span> {step.label}
            </li>
          ))}
        </ol>
        <p>Nothing is uploaded. About 10 seconds.</p>
      </section>
    </main>
  )
}
