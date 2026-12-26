import { useEffect } from 'react'
import { ExportPanel } from './components/ExportPanel'
import { GettingReady } from './components/GettingReady'
import { ScanProgress } from './components/ScanProgress'
import { ProposalList } from './components/sidebar/ProposalList'
import { SystemBanners } from './components/SystemBanners'
import { TopBar } from './components/TopBar'
import { UploadScreen } from './components/UploadScreen'
import { PdfViewer } from './components/viewer/PdfViewer'
import { WarningsBar } from './components/WarningsBar'
import { reviewSequence, useStore } from './state/store'
import { useSystem } from './state/system'

export default function App() {
  const view = useStore((s) => s.view)
  const link = useSystem((s) => s.link)
  const notice = useStore((s) => s.notice)
  const clearNotice = useStore((s) => s.clearNotice)

  useEffect(() => useSystem.getState().watch(), [])

  const ready = link === 'running'
  useEffect(() => {
    if (!ready || useStore.getState().docId) return
    // Restore an in-progress review session after a refresh (#<docId>).
    // Only a document id: the desktop shell's #bb_token=... is not a session.
    const docId = window.location.hash.slice(1)
    if (/^[a-f0-9]{12}$/.test(docId)) useStore.getState().restoreSession(docId)
  }, [ready])

  useEffect(() => {
    if (!notice) return
    const t = window.setTimeout(() => clearNotice(), 3200)
    return () => window.clearTimeout(t)
  }, [notice, clearNotice])

  // Keyboard review loop: Delete/Backspace reject/remove; a accept; r reject;
  // j/k or arrows move selection.
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement
      if (['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName)) return
      if (target.isContentEditable) return

      const {
        selectedId, proposals, removeProposal, setStatusForName, scrollTo, reviewOrder,
      } = useStore.getState()
      // Same rows, same order as the sidebar shows.
      const rows = reviewSequence(proposals, reviewOrder)
      const ordered = rows.map((d) => d.proposal)
      if (ordered.length === 0) return

      const key = e.key
      const idx = selectedId
        ? rows.findIndex((d) => d.occurrences.some((p) => p.id === selectedId))
        : -1

      if (key === 'j' || key === 'ArrowDown') {
        e.preventDefault()
        const next = ordered[Math.min(ordered.length - 1, Math.max(0, idx) + 1)]
        if (next) scrollTo(next.id)
        return
      }
      if (key === 'k' || key === 'ArrowUp') {
        e.preventDefault()
        const prev = ordered[Math.max(0, (idx < 0 ? 0 : idx) - 1)]
        if (prev) scrollTo(prev.id)
        return
      }

      if (!selectedId) {
        if (key === 'a' || key === 'r' || key === 'Delete' || key === 'Backspace') {
          scrollTo(ordered[0].id)
        }
        return
      }

      const proposal = proposals.find((p) => p.id === selectedId)
      if (!proposal) return

      if (key === 'a' || key === 'A') {
        e.preventDefault()
        void setStatusForName(selectedId, 'accepted')
        return
      }
      if (key === 'r' || key === 'R') {
        e.preventDefault()
        if (proposal.span) void setStatusForName(selectedId, 'rejected')
        return
      }
      if (key === 'Delete' || key === 'Backspace') {
        e.preventDefault()
        if (proposal.span) void setStatusForName(selectedId, 'rejected')
        else void removeProposal(selectedId)
      }
    }
    window.addEventListener('keydown', handler)
    return () => window.removeEventListener('keydown', handler)
  }, [])

  if (link === 'checking') return null
  if (link === 'starting') return <GettingReady />
  if (view === 'upload') return <UploadScreen />

  return (
    <div className="app-shell">
      <TopBar />
      {notice && (
        <div className="session-notice" role="status" aria-live="polite">
          {notice}
        </div>
      )}
      <SystemBanners />
      <WarningsBar />
      <main className="workspace">
        <ProposalList />
        <PdfViewer />
        <ExportPanel />
        <ScanProgress />
      </main>
    </div>
  )
}
