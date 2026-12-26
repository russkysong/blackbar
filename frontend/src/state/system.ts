import { create } from 'zustand'
import { api } from '../api/client'
import type { PartStatus, StartupStage } from '../types'
import { useStore } from './store'

/** Blackbar itself, as this page sees it: is it up, and which optional parts it has. */
export interface SystemState {
  link: 'checking' | 'starting' | 'running' | 'stopped'
  stage: StartupStage
  parts: PartStatus[] | null
  /** A part action the server refused, by part name. */
  refused: Record<string, string>
  watch: () => () => void
  loadParts: () => Promise<void>
  install: (name: string) => Promise<void>
  cancel: (name: string) => Promise<void>
  turn: (name: string, on: boolean) => Promise<void>
}

const STARTING_MS = 400
const RUNNING_MS = 4000
const STOPPED_MS = 1500
const INSTALLING_MS = 500
/** One lost answer can be a busy moment; two in a row is a stopped program. */
const MISSES_TO_STOP = 2

export const isBusy = (part: PartStatus) => part.state === 'downloading' || part.state === 'installing'
/** In use, not merely present. */
export const isReady = (part: PartStatus) => part.state === 'installed'

export const useSystem = create<SystemState>((set, get) => {
  let instance: string | null = null
  let misses = 0
  let partsTimer: ReturnType<typeof setTimeout> | null = null

  const arrived = async (restarted: boolean) => {
    const main = useStore.getState()
    main.clearError()
    await Promise.all([main.loadConfig(), get().loadParts()])
    // The open document is on disk; pick its review up from the new process.
    if (restarted && main.docId) await main.restoreSession(main.docId)
  }

  const check = async (): Promise<number> => {
    try {
      const health = await api.health()
      if (health.app !== 'blackbar') throw new Error('another program answered')
      misses = 0
      const restarted = instance !== null && instance !== health.instance
      if (health.stage !== 'ready') {
        // A review that is already open stays visible while a restart loads.
        set({ stage: health.stage, link: instance === null ? 'starting' : get().link })
        return STARTING_MS
      }
      const wasRunning = get().link === 'running'
      instance = health.instance
      set({ stage: 'ready', link: 'running' })
      if (!wasRunning || restarted) void arrived(restarted)
      return RUNNING_MS
    } catch {
      misses += 1
      if (misses < MISSES_TO_STOP) return STARTING_MS
      set({ link: 'stopped' })
      return STOPPED_MS
    }
  }

  const put = (part: PartStatus) =>
    set((s) => ({
      parts: s.parts?.map((p) => (p.name === part.name ? part : p)) ?? null,
      refused: { ...s.refused, [part.name]: '' },
    }))

  const act = async (name: string, action: () => Promise<PartStatus>) => {
    try {
      put(await action())
      await get().loadParts()
    } catch (e) {
      set((s) => ({ refused: { ...s.refused, [name]: e instanceof Error ? e.message : String(e) } }))
    }
  }

  return {
    link: 'checking',
    stage: 'detection',
    parts: null,
    refused: {},

    watch: () => {
      let timer: ReturnType<typeof setTimeout>
      let watching = true
      const next = async () => {
        const wait = await check()
        if (watching) timer = setTimeout(next, wait)
      }
      void next()
      return () => {
        watching = false
        clearTimeout(timer)
      }
    },

    loadParts: async () => {
      const before = get().parts
      let parts: PartStatus[]
      try {
        parts = await api.parts()
      } catch {
        // The heartbeat reports a stopped Blackbar; a running download is asked about again.
        if (before?.some(isBusy)) schedule()
        return
      }
      set({ parts })
      if (parts.some(isBusy)) schedule()
      const changed = parts.some((part) => before?.find((p) => p.name === part.name)?.state !== part.state)
      if (before && changed) {
        await useStore.getState().loadConfig()
        openWaitingFile(parts)
      }
    },

    install: (name) => act(name, () => api.installPart(name)),
    cancel: (name) => act(name, () => api.cancelPart(name)),
    turn: (name, on) => act(name, () => api.switchPart(name, on)),
  }

  function schedule() {
    if (partsTimer) clearTimeout(partsTimer)
    partsTimer = setTimeout(() => void get().loadParts(), INSTALLING_MS)
  }
})

function openWaitingFile(parts: PartStatus[]) {
  const { waitingFile, uploadDocument } = useStore.getState()
  const part = parts.find((p) => p.name === waitingFile?.need.part)
  if (waitingFile && part && isReady(part)) void uploadDocument(waitingFile.file)
}
