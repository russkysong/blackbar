import { afterEach, describe, expect, it, vi } from 'vitest'
import { api, apiBase, ApiError, appToken, backendUrl } from './client'

describe('desktop API routing', () => {
  it('uses the packaged backend URL when Tauri passes one', () => {
    const base = apiBase('?bb_api=http://127.0.0.1:49152/api/v1/', '#bb_token=secret')

    expect(base).toBe('http://127.0.0.1:49152/api/v1')
    expect(appToken('', '#bb_token=secret')).toBe('secret')
    expect(backendUrl('/api/v1/documents/d1/file', base)).toBe(
      'http://127.0.0.1:49152/api/v1/documents/d1/file',
    )
  })

  it('accepts other loopback spellings of the backend URL', () => {
    expect(apiBase('?bb_api=http://localhost:49152/api/v1')).toBe('http://localhost:49152/api/v1')
    expect(apiBase('', '#bb_api=http://[::1]:49152/api/v1')).toBe('http://[::1]:49152/api/v1')
  })

  it.each([
    'https://attacker.example/api/v1',
    'http://127.0.0.1.attacker.example:8000/api/v1',
    'http://user:pass@127.0.0.1:8000/api/v1',
    'http://192.168.0.10:8000/api/v1',
    'http://127.0.0.1:8000/collect',
    'http://127.0.0.1:8000/api/v1?x=1',
    'javascript:alert(1)',
    '//attacker.example/api/v1',
    'not a url',
  ])('ignores a non-loopback or malformed backend URL: %s', (value) => {
    const query = `?bb_api=${encodeURIComponent(value)}`
    expect(apiBase(query)).toBe('/api/v1')
    expect(apiBase('', `#bb_api=${encodeURIComponent(value)}`)).toBe('/api/v1')
  })

  it('keeps browser builds on same-origin API paths', () => {
    expect(apiBase('')).toBe('/api/v1')
    expect(backendUrl('/api/v1/config', '/api/v1')).toBe('/api/v1/config')
  })

  it('explains when the local API is not reachable', async () => {
    const originalFetch = globalThis.fetch
    globalThis.fetch = (() => Promise.reject(new TypeError('failed'))) as typeof fetch

    try {
      await api.getConfig()
      throw new Error('expected getConfig to fail')
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError)
      expect((e as ApiError).status).toBe(0)
      expect((e as Error).message).toBe(
        'Local Blackbar API is not reachable. Start it with redactor serve, then reload.',
      )
    } finally {
      globalThis.fetch = originalFetch
    }
  })

  describe('after the app rewrites the URL hash', () => {
    afterEach(() => {
      vi.unstubAllGlobals()
      vi.resetModules()
    })

    it('keeps the launch token and backend for later requests', async () => {
      const location = {
        search: '?bb_api=http://127.0.0.1:49152/api/v1',
        hash: '#bb_token=secret',
      }
      vi.stubGlobal('window', { location })
      const calls: Array<[string, RequestInit | undefined]> = []
      vi.stubGlobal('fetch', (url: string, init?: RequestInit) => {
        calls.push([url, init])
        return Promise.resolve(new Response('{}', { status: 200 }))
      })
      vi.resetModules()
      const fresh = await import('./client')

      location.hash = '#0123456789ab'
      await fresh.api.getConfig()

      expect(calls[0][0]).toBe('http://127.0.0.1:49152/api/v1/config')
      expect(new Headers(calls[0][1]?.headers).get('x-blackbar-token')).toBe('secret')
      expect(fresh.api.fileUrl('0123456789ab')).toBe(
        'http://127.0.0.1:49152/api/v1/documents/0123456789ab/file?bb_token=secret',
      )
    })
  })
})
