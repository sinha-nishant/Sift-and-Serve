import type { SupabaseClient } from '@supabase/supabase-js'
import { fireEvent, screen } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { ChatSwitch } from './ChatSwitch'

// The Kitchen's Recipe chat switch (spec-reader-chat §4 Kill switch, §10.6): the Admin turns
// chat on and off; it can't be turned on while the server lacks chat's keys. FastAPI is a fake.

const supabase = {
  auth: {
    getSession: () => Promise.resolve({ data: { session: { access_token: 'aal2-token' } }, error: null }),
  },
} as unknown as SupabaseClient

const CHAT = `${BASE_PATH}/api/admin/chat`

function stubFetch(...responses: Response[]) {
  const fetch = vi.fn((..._args: unknown[]) => Promise.resolve(responses.shift()!))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('the switch shows whether Recipe chat is on', async () => {
  stubFetch(Response.json({ enabled: false, configured: true }))
  renderWithQuery(<ChatSwitch supabase={supabase} />)

  const toggle = await screen.findByRole('switch', { name: 'Recipe chat' })
  expect(toggle).not.toBeChecked()
  expect(toggle).toBeEnabled()
  expect(screen.getByText('Off: Readers don’t see chat.')).toBeInTheDocument()
})

test('turning it on sends a PUT and shows the answer', async () => {
  const fetch = stubFetch(
    Response.json({ enabled: false, configured: true }),
    Response.json({ enabled: true, configured: true }),
  )
  renderWithQuery(<ChatSwitch supabase={supabase} />)

  fireEvent.click(await screen.findByRole('switch', { name: 'Recipe chat' }))

  expect(await screen.findByText('On: Readers can chat about published recipes.')).toBeInTheDocument()
  expect(screen.getByRole('switch', { name: 'Recipe chat' })).toBeChecked()
  const [url, init] = fetch.mock.calls[1] as [string, RequestInit]
  expect(url).toBe(CHAT)
  expect(init.method).toBe('PUT')
  expect(JSON.parse(String(init.body))).toEqual({ enabled: true })
  expect(new Headers(init.headers).get('Authorization')).toBe('Bearer aal2-token')
})

test('without chat’s keys on the server the switch is disabled', async () => {
  stubFetch(Response.json({ enabled: true, configured: false }))
  renderWithQuery(<ChatSwitch supabase={supabase} />)

  const toggle = await screen.findByRole('switch', { name: 'Recipe chat' })
  expect(toggle).toBeDisabled()
  expect(screen.getByText('Not configured on the server.')).toBeInTheDocument()
})

test('a refused change says why and keeps the switch as it was', async () => {
  stubFetch(
    Response.json({ enabled: false, configured: true }),
    Response.json({ detail: 'Can’t reach the database. Try again shortly.' }, { status: 503 }),
  )
  renderWithQuery(<ChatSwitch supabase={supabase} />)

  fireEvent.click(await screen.findByRole('switch', { name: 'Recipe chat' }))

  expect(await screen.findByText('Can’t reach the database. Try again shortly.')).toBeInTheDocument()
  expect(screen.getByRole('switch', { name: 'Recipe chat' })).not.toBeChecked()
})
