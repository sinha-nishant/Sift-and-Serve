import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { BASE_PATH } from '../../basePath'
import { routes } from '../../routes'
import type { LevelState } from '../recipe'
import { BROWNIES } from '../testRecipe'
import { RewriteBar } from './RewriteBar'
import type { RewriteOutcome } from './rewrite'
import { streamParts } from './rewrite'
import { CHAT_BROWNIES } from './testChatPage'
import rewriteStream from './fixtures/rewrite.sse?raw'

// The Level rewrite bar (spec-reader-chat §3.7, §5.3, §6.8): its states and copy, and on the page,
// when it shows, what it sends, and the page after.

vi.mock('../../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: null } }) } }),
}))

const FAILED_STREAM = [
  'data: {"type":"start","messageId":"msg-4","messageMetadata":{"chat_used":3,"chat_limit":10,"day_used":5,"day_limit":15,"next_free_in_hours":null}}',
  'data: {"type":"data-edits-failed","data":{}}',
  'data: {"type":"message-metadata","messageMetadata":{"chat_used":2,"chat_limit":10,"day_used":4,"day_limit":15,"next_free_in_hours":null}}',
  'data: {"type":"finish"}',
  'data: [DONE]',
  '',
].join('\n\n')

beforeEach(() => {
  localStorage.clear()
  sessionStorage.clear()
})

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('the bar', () => {
  function bar(props: Partial<Parameters<typeof RewriteBar>[0]> = {}) {
    const run = props.run ?? vi.fn(() => Promise.resolve<RewriteOutcome>({ kind: 'done' }))
    renderWithQuery(<RewriteBar level="Beginner" limited={false} busy={false} {...props} run={run} />)
    return { run, region: screen.getByRole('region', { name: 'Rewrite the steps' }) }
  }

  it('says what the Level is missing and offers the rewrite, counted as a message', () => {
    const { region } = bar()
    expect(region).toHaveTextContent(
      "Your ingredient and equipment changes are shown. These Beginner steps don't have your other changes yet.",
    )
    const button = within(region).getByRole('button', { name: 'Rewrite the steps for Beginner (1 of your 10 messages)' })
    expect(button).toBeEnabled()
    expect(button).toHaveClass('border-sage-line', 'text-sage')
  })

  it('shows a sage spinner and a status line while it runs', async () => {
    let finish: (outcome: RewriteOutcome) => void = () => {}
    const { run, region } = bar({ run: vi.fn(() => new Promise<RewriteOutcome>((done) => (finish = done))) })
    fireEvent.click(within(region).getByRole('button'))
    const status = within(region).getByRole('status')
    expect(status).toHaveTextContent('Rewriting the steps for Beginner…')
    expect(status.querySelector('.animate-spin')).toHaveClass('border-t-sage')
    expect(within(region).queryByRole('button')).toBeNull()
    expect(run).toHaveBeenCalledTimes(1)
    finish({ kind: 'done' })
    await waitFor(() => expect(within(region).queryByRole('status')).toBeNull())
  })

  it('after a failure says so and keeps the button to try again', async () => {
    const { region } = bar({ run: vi.fn(() => Promise.resolve<RewriteOutcome>({ kind: 'failed' })) })
    fireEvent.click(within(region).getByRole('button'))
    expect(await within(region).findByRole('alert')).toHaveTextContent("Couldn't rewrite these steps. Try again.")
    expect(within(region).getByRole('button', { name: /^Rewrite the steps for Beginner/ })).toBeEnabled()
  })

  it('with no messages left says so, and the button is disabled', () => {
    const { region } = bar({ limited: true })
    expect(region).toHaveTextContent('No messages left to rewrite these steps.')
    expect(within(region).getByRole('button')).toBeDisabled()
  })

  it('a limit reached on pressing it is the same as no messages left', async () => {
    const { region } = bar({ run: vi.fn(() => Promise.resolve<RewriteOutcome>({ kind: 'limit' })) })
    fireEvent.click(within(region).getByRole('button'))
    expect(await within(region).findByText('No messages left to rewrite these steps.')).toBeInTheDocument()
    expect(within(region).getByRole('button')).toBeDisabled()
  })

  it('is disabled while a chat reply streams', () => {
    const { region } = bar({ busy: true })
    expect(within(region).getByRole('button')).toBeDisabled()
  })
})

it('reads the rewrite stream’s parts, skipping pings and [DONE]', () => {
  expect(streamParts(`: ping\n\n${rewriteStream}`).map((part) => part.type)).toEqual(['start', 'data-chat-edits', 'finish'])
})

describe('on the page', () => {
  type Server = { states: Record<string, LevelState>; rewrite: () => string; signedIn?: boolean; at?: string }

  // The live page, chat off in `chat/config`, a chat with edits (its page opens at `at`, Beginner
  // unless said), its page with the current Level states, and the rewrite's stream, which sets
  // `states` as the server would.
  function serve(server: Server) {
    const fetch = vi.fn((url: string, init: RequestInit = {}) => {
      const [path = '', query = ''] = url.split('?')
      const params = new URLSearchParams(query)
      const method = init.method ?? 'GET'
      const body = init.body ? (JSON.parse(String(init.body)) as Record<string, unknown>) : {}
      if (path.endsWith('/chat/config')) return Promise.resolve(Response.json({ available: false }))
      if (path.endsWith('/chat/page')) {
        const level = params.get('level') ?? body.level ?? 'hobbyist'
        return Promise.resolve(Response.json({ ...CHAT_BROWNIES, level, level_states: { ...server.states } }))
      }
      if (path.endsWith('/chat') && method === 'POST')
        return Promise.resolve(new Response(server.rewrite(), { headers: { 'content-type': 'text/event-stream' } }))
      if (path.endsWith('/chat'))
        return Promise.resolve(
          Response.json({
            messages: [],
            version: CHAT_BROWNIES.version,
            live_version: CHAT_BROWNIES.live_version,
            state: { level: server.at ?? 'beginner', has_edits: true, level_states: { ...server.states }, counts: {} },
          }),
        )
      if (path.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
      return Promise.resolve(Response.json({ ...BROWNIES, level: params.get('level') ?? 'hobbyist' }))
    })
    vi.stubGlobal('fetch', fetch)
    if (server.signedIn ?? true) localStorage.setItem('sb-example-auth-token', '{}')
    return fetch
  }

  function openAt(level: string) {
    const router = createMemoryRouter(routes, {
      basename: BASE_PATH,
      initialEntries: [`/recipes/brownies?level=${level}`],
    })
    renderWithQuery(<RouterProvider router={router} />)
  }

  const posts = (fetch: ReturnType<typeof vi.fn>) =>
    fetch.mock.calls
      .filter(([url, init]) => String(url).endsWith('/chat') && (init as RequestInit | undefined)?.method === 'POST')
      .map(([, init]) => JSON.parse(String((init as RequestInit).body)) as Record<string, unknown>)

  const regionOf = () => screen.findByRole('region', { name: 'Rewrite the steps' })

  it('shows above the Method at a Level with none of the Step changes, and rewrites it', async () => {
    const server: Server = {
      states: { hobbyist: 'own_edits', beginner: 'none', expert: 'none' },
      rewrite: () => {
        server.states = { ...server.states, beginner: 'rewritten' }
        return rewriteStream
      },
    }
    const fetch = serve(server)
    openAt('beginner')
    const region = await regionOf()
    const method = screen.getByRole('region', { name: 'Method' })
    expect(method).toContainElement(region)
    expect(region.compareDocumentPosition(within(method).getByRole('article', { name: 'Step 1' }))).toBe(
      Node.DOCUMENT_POSITION_FOLLOWING,
    )

    fireEvent.click(within(region).getByRole('button', { name: 'Rewrite the steps for Beginner (1 of your 10 messages)' }))

    await waitFor(() => expect(screen.queryByRole('region', { name: 'Rewrite the steps' })).toBeNull())
    expect(posts(fetch)).toEqual([{ kind: 'rewrite', target_level: 'beginner', level: 'beginner', scale: 1 }])
    const pages = fetch.mock.calls.map(([url]) => String(url)).filter((url) => url.includes('/chat/page'))
    expect(pages.at(-1)).toContain('level=beginner')
  })

  it('shows at a stale Level', async () => {
    serve({ states: { hobbyist: 'own_edits', beginner: 'stale', expert: 'none' }, rewrite: () => rewriteStream })
    openAt('beginner')
    expect(await regionOf()).toHaveTextContent('These Beginner steps')
  })

  it.each([['hobbyist'], ['expert']])('is hidden at own_edits and rewritten (%s)', async (level) => {
    serve({ states: { hobbyist: 'own_edits', beginner: 'none', expert: 'rewritten' }, rewrite: () => rewriteStream, at: level })
    openAt(level)
    await screen.findByRole('radiogroup', { name: 'Recipe' })
    await waitFor(() => expect(document.querySelector('[data-chat-mark]')).not.toBeNull())
    expect(screen.queryByRole('region', { name: 'Rewrite the steps' })).toBeNull()
  })

  it('is hidden on “Original”', async () => {
    serve({ states: { hobbyist: 'own_edits', beginner: 'none', expert: 'none' }, rewrite: () => rewriteStream })
    openAt('beginner')
    await regionOf()
    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Recipe' })).getByRole('radio', { name: 'Original' }))
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Rewrite the steps' })).toBeNull())
  })

  it('stays after a rewrite that failed twice, with the failure and the button', async () => {
    const fetch = serve({ states: { hobbyist: 'own_edits', beginner: 'none', expert: 'none' }, rewrite: () => FAILED_STREAM })
    openAt('beginner')
    fireEvent.click(within(await regionOf()).getByRole('button'))
    const region = await regionOf()
    expect(await within(region).findByRole('alert')).toHaveTextContent("Couldn't rewrite these steps. Try again.")
    expect(within(region).getByRole('button')).toBeEnabled()
    expect(posts(fetch)).toHaveLength(1)
  })

  it('an anonymous tab sends its blob and keeps the new one', async () => {
    sessionStorage.setItem(
      'recipes.chat.brownies',
      JSON.stringify({ blob: 'old-blob', messages: [], firstLevel: 'beginner', editLevel: 'beginner' }),
    )
    const stream = rewriteStream.replace(
      'data: {"type":"finish"}',
      'data: {"type":"data-chat-state","data":{"blob":"new-blob"}}\n\ndata: {"type":"finish"}',
    )
    const fetch = serve({
      states: { hobbyist: 'own_edits', beginner: 'none', expert: 'none' },
      rewrite: () => stream,
      signedIn: false,
    })
    openAt('beginner')
    fireEvent.click(within(await regionOf()).getByRole('button'))
    await waitFor(() => expect(posts(fetch)).toHaveLength(1))
    expect(posts(fetch)[0]).toMatchObject({ kind: 'rewrite', target_level: 'beginner', blob: 'old-blob' })
    await waitFor(() =>
      expect(JSON.parse(sessionStorage.getItem('recipes.chat.brownies')!)).toMatchObject({ blob: 'new-blob' }),
    )
    // The page is asked for again with the new blob.
    await waitFor(() => {
      const last = fetch.mock.calls.filter(([url]) => String(url).endsWith('/chat/page')).at(-1)!
      expect(JSON.parse(String((last[1] as RequestInit).body))).toMatchObject({ blob: 'new-blob', level: 'beginner' })
    })
  })
})

it('the panel’s counter takes the rewrite’s counts, and the rewrite is not in the log', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} }))
  localStorage.setItem('sb-example-auth-token', '{}')
  let states: Record<string, LevelState> = { hobbyist: 'own_edits', beginner: 'none', expert: 'none' }
  const counts = { chat_used: 1, chat_limit: 10, day_used: 1, day_limit: 15, next_free_in_hours: null }
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string, init: RequestInit = {}) => {
      const [path = '', query = ''] = url.split('?')
      const method = init.method ?? 'GET'
      if (path.endsWith('/chat/config'))
        return Promise.resolve(Response.json({ available: true, siteKey: 'site-key', day_used: 1, day_limit: 15, next_free_in_hours: null }))
      if (path.endsWith('/chat/page'))
        return Promise.resolve(Response.json({ ...CHAT_BROWNIES, level: new URLSearchParams(query).get('level'), level_states: { ...states } }))
      if (path.endsWith('/chat') && method === 'POST') {
        states = { ...states, beginner: 'rewritten' }
        return Promise.resolve(new Response(rewriteStream, { headers: { 'content-type': 'text/event-stream' } }))
      }
      if (path.endsWith('/chat'))
        return Promise.resolve(
          Response.json({
            messages: [
              { id: 'u1', role: 'user', parts: [{ type: 'text', text: 'I don’t have a sieve.' }] },
              { id: 'a1', role: 'assistant', parts: [{ type: 'text', text: 'Use a whisk.' }] },
            ],
            version: CHAT_BROWNIES.version,
            live_version: CHAT_BROWNIES.live_version,
            state: { level: 'beginner', has_edits: true, level_states: { ...states }, counts },
          }),
        )
      if (path.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
      return Promise.resolve(Response.json(BROWNIES))
    }),
  )
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/brownies?level=beginner'] })
  renderWithQuery(<RouterProvider router={router} />)
  fireEvent.click(await screen.findByRole('button', { name: /Ask about the recipe/ }))
  const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
  expect(await within(panel).findByText('1 of 10 in this chat · 1 of 15 today')).toBeInTheDocument()

  const region = await screen.findByRole('region', { name: 'Rewrite the steps' })
  fireEvent.click(within(region).getByRole('button'))

  expect(await within(panel).findByText('3 of 10 in this chat · 5 of 15 today')).toBeInTheDocument()
  await waitFor(() => expect(screen.queryByRole('region', { name: 'Rewrite the steps' })).toBeNull())
  expect(within(panel).getAllByText(/Use a whisk\./)).toHaveLength(1)
})
