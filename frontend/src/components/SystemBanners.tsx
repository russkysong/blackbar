import { pageRanges, localOcrReady } from '../lib/ocrSkip'
import { useStore } from '../state/store'
import { useSystem } from '../state/system'
import type { PartStatus } from '../types'
import { PartAction } from './PartAction'

export function SystemBanners() {
  const link = useSystem((s) => s.link)
  if (link === 'stopped') {
    return (
      <div className="banner bad" role="alert">
        <p>
          <strong>Blackbar has stopped.</strong> Your work so far is saved on this computer. Start it again
          with <code>redactor serve</code>.
        </p>
      </div>
    )
  }
  return (
    <>
      <WaitingFileBanner />
      <ScannedPagesBanner />
    </>
  )
}

function WaitingFileBanner() {
  const waiting = useStore((s) => s.waitingFile)
  const drop = useStore((s) => s.dropWaitingFile)
  const part = useSystem((s) => s.parts?.find((p) => p.name === waiting?.need.part))
  if (!waiting) return null
  return (
    <MissingPartBanner
      lead={`${waiting.file.name} is ${waiting.need.kind}.`}
      verb="Opening it needs"
      part={part}
      instead={waiting.need.instead}
      onDismiss={drop}
    />
  )
}

/** Scanned pages in the open document that no reader on this computer can read yet. */
function ScannedPagesBanner() {
  const meta = useStore((s) => s.meta)
  const inReview = useStore((s) => s.view === 'review')
  const tools = useStore((s) => s.config?.tools)
  const running = useStore((s) => s.detection?.status === 'running')
  const part = useSystem((s) => s.parts?.find((p) => p.name === 'tesseract'))
  const scans = meta?.scanned_pages.filter((p) => !p.ocr_used) ?? []
  if (!inReview || !tools || scans.length === 0) return null

  const pages = `Page${scans.length === 1 ? '' : 's'} ${pageRanges(scans.map((p) => p.page + 1))}`
  const are = scans.length === 1 ? 'is a scan.' : 'are scans.'
  if (!localOcrReady(tools)) {
    return <MissingPartBanner lead={`${pages} ${are}`} verb="Reading them needs" part={part} />
  }
  // Read before a reader was installed: one press reads them now.
  if (running || !scans.every((p) => p.ocr_skip_reason === 'unavailable')) return null
  return (
    <div className="banner" role="status">
      <p><strong>{pages} {are}</strong> Blackbar can read them now. That starts this review over.</p>
      <button type="button" className="primary part-button" onClick={() => void useStore.getState().startDetection('standard')}>
        Read them now
      </button>
    </div>
  )
}

function MissingPartBanner({ lead, verb, part, instead, onDismiss }: {
  lead: string
  verb: string
  part: PartStatus | undefined
  instead?: string
  onDismiss?: () => void
}) {
  const refused = useSystem((s) => (part ? s.refused[part.name] : ''))
  if (!part) return null
  const problem = part.error || refused
  const missing = part.state === 'missing'
  return (
    <div className="banner" role="status">
      <p>
        <strong>{lead}</strong> {verb}{' '}
        <a href={part.link} target="_blank" rel="noreferrer">{part.title}</a>
        {missing && ', which is not installed'}.
        {part.note && ` ${part.note}`}
        {instead && (part.note || part.size === null) && ` ${instead}`}
        {problem && <span className="part-problem" role="alert"> {problem}</span>}
      </p>
      <span className="banner-actions">
        <PartAction part={part} primary />
        {onDismiss && <button type="button" className="mini" onClick={onDismiss}>Not now</button>}
      </span>
    </div>
  )
}
