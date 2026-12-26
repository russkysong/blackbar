import { renderToStaticMarkup } from 'react-dom/server'
import { afterEach, expect, it, vi } from 'vitest'
import { UploadScreen } from './UploadScreen'
import { legacyFormatNeed } from '../lib/uploadError'
import { useStore } from '../state/store'
import { useSystem } from '../state/system'
import type { PartStatus } from '../types'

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

vi.mock('../state/system', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../state/system')>()
  return {
    ...actual,
    useSystem: Object.assign(
      (selector: (state: import('../state/system').SystemState) => unknown) => selector(actual.useSystem.getState()),
      actual.useSystem,
    ),
  }
})

const part = (name: string, title: string): PartStatus => ({
  name, title, line: 'Opens files.', link: 'https://example.org', state: 'missing', size: 6_900_000, done: 0,
  official_download: 'https://example.org/get', note: '', error: '', can_turn_on: false, can_turn_off: false,
})

afterEach(() => {
  vi.restoreAllMocks()
  useStore.setState(useStore.getInitialState(), true)
  useSystem.setState(useSystem.getInitialState(), true)
})

it('lists the optional parts before a file is picked, without terminal commands', () => {
  useSystem.setState({ link: 'running', parts: [part('libreoffice', 'LibreOffice'), part('hwpforge', 'HwpForge')] })
  const html = renderToStaticMarkup(<UploadScreen />)
  expect(html).toContain('Optional parts · 0 of 2 installed')
  expect(html).toContain('LibreOffice')
  expect(html).toContain('Install · 7 MB')
  expect(html).not.toMatch(/redactor doctor|pip install|REDACTOR_/)
})

it('shows the missing part, with its button, for a file that needs it', () => {
  useStore.setState({
    waitingFile: { file: new File([], 'contract.hwp'), need: legacyFormatNeed('contract.hwp', {})! },
  })
  useSystem.setState({ link: 'running', parts: [part('hwpforge', 'HwpForge')] })
  const html = renderToStaticMarkup(<UploadScreen />)
  expect(html).toContain('contract.hwp is a Hangul file.')
  expect(html).toContain('which is not installed')
  expect(html).toContain('Install · 7 MB')
  expect(html).not.toContain('Optional parts ·')
})

it('links to the makers page where Blackbar cannot install a part', () => {
  useSystem.setState({ link: 'running', parts: [{ ...part('tesseract', 'Tesseract'), size: null }] })
  const html = renderToStaticMarkup(<UploadScreen />)
  expect(html).toContain('Open download page')
  expect(html).not.toContain('Install ·')
})

it('says it has stopped and how to start again', () => {
  useSystem.setState({ link: 'stopped' })
  useStore.setState({ error: 'Local Blackbar API is not reachable. Start it with redactor serve, then reload.' })
  const html = renderToStaticMarkup(<UploadScreen />)
  expect(html).toContain('Blackbar has stopped.')
  expect(html).toContain('redactor serve')
  expect(html).not.toContain('API is not reachable')
})

it('disables file selection and announces progress while opening a document', () => {
  useStore.setState({ busy: 'Uploading…' })
  const html = renderToStaticMarkup(<UploadScreen />)
  expect(html).toMatch(/<button[^>]*disabled=""[^>]*aria-busy="true"/)
  expect(html).toMatch(/<input[^>]*type="file"[^>]*disabled=""/)
  expect(html).toContain('Opening your document…')
  expect(html).toContain('aria-live="polite"')
})
