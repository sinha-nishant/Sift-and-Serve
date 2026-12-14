import { act, renderHook, waitFor } from '@testing-library/react'
import { QueryClientProvider } from '@tanstack/react-query'
import type { ReactNode } from 'react'
import { afterEach, expect, test, vi } from 'vitest'
import { testQueryClient } from '../../testQuery'
import { DEFAULT_CHOICES } from '../recipe'
import { useChatPage } from './chatPage'
import { CHAT_BROWNIES, CHAT_ORIGINAL } from './testChatPage'

// A signed-in person's session, for sessionFetch.
vi.mock('../../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: { access_token: 'token' } } }) } }),
}))

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
})

test('a turn that ends while another chat page loads, and whose own page then fails, still asks for the page on screen', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  let originals = 0
  let changedFails = false
  const fetch = vi.fn((url: string, init: RequestInit = {}) => {
    const [path = '', query = ''] = url.split('?')
    const view = new URLSearchParams(query).get('view')
    if (path.endsWith('/chat/page') && view === 'original') {
      originals += 1
      // The first Original is still on its way when the turn ends: only its cancel ends it.
      if (originals === 1) {
        return new Promise<Response>((_, reject) =>
          init.signal?.addEventListener('abort', () => reject(new DOMException('Aborted', 'AbortError'))),
        )
      }
      return Promise.resolve(Response.json(CHAT_ORIGINAL))
    }
    if (path.endsWith('/chat/page')) {
      if (changedFails) return Promise.resolve(Response.json({ detail: 'Try again.' }, { status: 503 }))
      return Promise.resolve(Response.json(CHAT_BROWNIES))
    }
    if (path.endsWith('/chat'))
      return Promise.resolve(
        Response.json({
          messages: [],
          version: CHAT_BROWNIES.version,
          live_version: CHAT_BROWNIES.live_version,
          state: { level: 'hobbyist', has_edits: true, level_states: CHAT_BROWNIES.level_states },
        }),
      )
    throw new Error(`unexpected ${url}`)
  })
  vi.stubGlobal('fetch', fetch)
  const client = testQueryClient()
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={client}>{children}</QueryClientProvider>
  )
  const { result } = renderHook(() => useChatPage('brownies', DEFAULT_CHOICES, () => {}), { wrapper })
  await waitFor(() => expect(result.current.pageView).toBe('changed'))

  act(() => result.current.setView('original'))
  await waitFor(() => expect(originals).toBe(1))
  expect(result.current.busy).toBe(true)

  changedFails = true
  act(() => result.current.refresh())

  await waitFor(() => expect(result.current.pageView).toBe('original'))
  expect(result.current.busy).toBe(false)
  expect(originals).toBe(2)
})
