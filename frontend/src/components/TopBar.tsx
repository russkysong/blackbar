import { reviewCounts, useStore } from '../state/store'
import { IconCheck, IconFile, IconFindMore, IconLock, IconPlus } from './icons'
import { StatusChip } from './StatusChip'

export function TopBar() {
  const meta = useStore((s) => s.meta)
  const detection = useStore((s) => s.detection)
  const proposals = useStore((s) => s.proposals)
  const config = useStore((s) => s.config)
  const busy = useStore((s) => s.busy)
  const exportInfo = useStore((s) => s.exportInfo)
  const startDetection = useStore((s) => s.startDetection)
  const newDocument = useStore((s) => s.newDocument)

  const tools = (config?.tools ?? {}) as Record<string, boolean>
  if (!meta) return null

  const running = detection?.status === 'running'
  const hasResults = proposals.length > 0 || detection?.status === 'done'
  const detectLabel = running
    ? 'Detecting…'
    : hasResults
      ? 'Re-detect'
      : 'Detect'
  const hasExtras = Boolean(tools.presidio || tools.gliner)

  const counts = reviewCounts(proposals)
  const decided = counts.accepted + counts.rejected
  const detectState: StepState = running ? 'active' : hasResults ? 'done' : 'todo'
  const reviewState: StepState =
    !hasResults ? 'todo' : proposals.length > 0 && counts.pending === 0 ? 'done' : 'active'
  const exportState: StepState = exportInfo ? 'done' : reviewState === 'done' ? 'active' : 'todo'
  const steps: { name: string; state: StepState; count?: string }[] = [
    { name: 'Detect', state: detectState },
    { name: 'Review', state: reviewState, count: proposals.length > 0 ? `${decided}/${proposals.length}` : undefined },
    { name: 'Export', state: exportState },
  ]
  // Narrow layouts have room for one step: the one the reviewer is on.
  const current = steps.find((s) => s.state !== 'done') ?? steps[steps.length - 1]

  return (
    <header className="topbar">
      <div className="brand" title="Blackbar">
        <img className="brand-mark" src="/favicon.svg" alt="" width={18} height={18} />
        <span className="brand-name">Blackbar</span>
      </div>
      <div className="doc-name" title={meta.filename}>
        <IconFile size={14} />
        <span className="doc-file">{meta.filename}</span>
        <span className="doc-pages">{meta.page_count} page{meta.page_count === 1 ? '' : 's'}</span>
      </div>

      <ol className="flow" aria-label="Redaction progress">
        {steps.map((step) => (
          <li
            key={step.name}
            className={`flow-step ${step.state}${step === current ? ' current' : ''}`}
            aria-current={step === current ? 'step' : undefined}
          >
            <span className="flow-mark" aria-hidden="true">{step.state === 'done' ? <IconCheck size={12} /> : null}</span>
            <span className="flow-name">{step.name}</span>
            {step.count && <span className="flow-count">{step.count}</span>}
          </li>
        ))}
      </ol>

      <div className="topbar-actions">
        <StatusChip />
        <span
          className="chip chip-local"
          title="Privacy: the review UI talks only to the localhost Blackbar API. Capability status is separate."
        >
          <IconLock size={13} />
          <span className="chip-text">Local only</span>
        </span>

        <span className="topbar-divider" aria-hidden="true" />

        <button
          type="button"
          className={hasResults ? 'on-ink detect' : 'on-ink detect primary'}
          onClick={() => startDetection('standard')}
          disabled={running || !!busy}
          title="Standard detection: regex, contract structure, and local NER. High precision. Nothing leaves this machine."
        >
          <span>{detectLabel}</span>
        </button>

        <button
          type="button"
          className="on-ink"
          onClick={() => startDetection('thorough')}
          disabled={running || !!busy}
          title={
            hasExtras
              ? 'Thorough: look harder with extra local detectors (e.g. GLiNER). May flag more noise — review carefully.'
              : 'Thorough: look harder. Extra local detectors (GLiNER/Presidio) are optional — install for more coverage.'
          }
        >
          <IconFindMore size={14} />
          <span>Find more</span>
        </button>

        <button
          type="button"
          className="on-ink ghost"
          onClick={newDocument}
          disabled={running || !!busy}
          title="Leave this document and upload another"
        >
          <IconPlus size={14} />
          <span>New</span>
        </button>
      </div>
    </header>
  )
}

type StepState = 'todo' | 'active' | 'done'
