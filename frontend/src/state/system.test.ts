import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { api } from '../api/client'
import type { PartStatus } from '../types'
import { useStore } from './store'
import { useSystem } from './system'

const health = (instance = 'one', stage: 'detection' | 'parts' | 'ready' = 'ready') =>
  ({ app: 'blackbar', instance, stage })

const hwpforge = (state: PartStatus['state']): PartStatus => ({
  name: 'hwpforge', title: 'HwpForge', line: '', link: '', state, size: 7, done: 0,
  official_download: '', note: '', error: '', can_turn_on: false, can_turn_off: false,
})

let stop = () => {}

beforeEach(() => {
  vi.useFakeTimers()
  vi.stubGlobal('window', globalThis)
  vi.spyOn(api, 'getConfig').mockResolvedValue({ tools: { libreoffice: false, hwp: false } })
  vi.spyOn(api, 'parts').mockResolvedValue([])
})

afterEach(() => {
  stop()
  vi.useRealTimers()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
  useStore.setState(useStore.getInitialState(), true)
  useSystem.setState(useSystem.getInitialState(), true)
})

it('goes from getting ready straight into the app, then notices a stop and a return', async () => {
  const ask = vi.spyOn(api, 'health').mockResolvedValue(health('a', 'detection'))
  const restore = vi.fn(async () => true)
  useStore.setState({ restoreSession: restore, docId: 'abc' })
  stop = useSystem.getState().watch()
  await vi.advanceTimersByTimeAsync(0)
  expect(useSystem.getState()).toMatchObject({ link: 'starting', stage: 'detection' })

  ask.mockResolvedValue(health('a'))
  await vi.advanceTimersByTimeAsync(500)
  expect(useSystem.getState().link).toBe('running')
  expect(restore).not.toHaveBeenCalled()

  ask.mockRejectedValue(new Error('gone'))
  await vi.advanceTimersByTimeAsync(4000)
  expect(useSystem.getState().link).toBe('running')
  await vi.advanceTimersByTimeAsync(500)
  expect(useSystem.getState().link).toBe('stopped')

  ask.mockResolvedValue(health('b'))
  await vi.advanceTimersByTimeAsync(2000)
  expect(useSystem.getState().link).toBe('running')
  expect(restore).toHaveBeenCalledExactlyOnceWith('abc')
})

it('does not take another program on the same address for Blackbar', async () => {
  vi.spyOn(api, 'health').mockResolvedValue({ status: 'ok' } as never)
  stop = useSystem.getState().watch()
  await vi.advanceTimersByTimeAsync(1000)
  expect(useSystem.getState().link).toBe('stopped')
})

it('holds a file that needs a part and opens it once the part is installed', async () => {
  const file = new File([], 'contract.hwp')
  const upload = vi.spyOn(api, 'upload').mockReturnValue(new Promise(() => {}))
  useStore.setState({ config: { tools: { libreoffice: false, hwp: false } } })
  useSystem.setState({ parts: [hwpforge('missing')] })

  await useStore.getState().uploadDocument(file)
  expect(upload).not.toHaveBeenCalled()
  expect(useStore.getState().waitingFile?.need.part).toBe('hwpforge')

  vi.spyOn(api, 'installPart').mockResolvedValue(hwpforge('downloading'))
  const list = vi.spyOn(api, 'parts').mockResolvedValue([hwpforge('downloading')])
  await useSystem.getState().install('hwpforge')
  await vi.advanceTimersByTimeAsync(1200)
  expect(upload).not.toHaveBeenCalled()

  list.mockResolvedValue([hwpforge('installed')])
  vi.mocked(api.getConfig).mockResolvedValue({ tools: { libreoffice: false, hwp: true } })
  await vi.advanceTimersByTimeAsync(600)
  expect(upload).toHaveBeenCalledExactlyOnceWith(file)
  expect(useStore.getState().waitingFile).toBeNull()
})

it('shows why a part could not be started', async () => {
  useSystem.setState({ parts: [hwpforge('missing')] })
  vi.spyOn(api, 'installPart').mockRejectedValue(new Error('not from this page'))
  await useSystem.getState().install('hwpforge')
  expect(useSystem.getState().refused.hwpforge).toBe('not from this page')
})
