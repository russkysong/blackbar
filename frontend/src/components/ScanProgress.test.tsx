import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { ScanProgress } from './ScanProgress'
import { useStore } from '../state/store'

vi.mock('../state/store', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../state/store')>()
  return {
    ...actual,
    useStore: Object.assign(
      (selector: (state: import('../state/store').AppState) => unknown) => selector(actual.useStore.getState()),
      actual.useStore,
    ),
  }
})

afterEach(() => { vi.restoreAllMocks(); useStore.setState(useStore.getInitialState(), true) })

it('does not keep the scanning overlay after detection has finished', () => {
  useStore.setState({
    detection: {
      status: 'done',
      done_chunks: 0,
      total_chunks: 0,
      warnings: [],
      error: null,
    },
    detectionStartedAt: Date.now(),
  })
  expect(renderToStaticMarkup(<ScanProgress />)).toBe('')
})

it('shows the active rescan level while preserving the completed scan level', () => {
  useStore.setState({
    detection: { status: 'running', done_chunks: 0, total_chunks: 0, warnings: [], error: null,
      level: 'standard', active_level: 'thorough' },
    detectionStartedAt: Date.now(),
  })
  expect(renderToStaticMarkup(<ScanProgress />)).toContain('Thorough detection')
})
