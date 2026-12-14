import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft } from './drafts'
import { processedDraft } from './testDraft'

// Pending changes (#56): a published Recipe is edited apart from the live one that Readers keep
// seeing, then published with "Publish changes" or discarded. FastAPI is a fake, as in
// review.test.tsx: the 5 s check serves `served`, and each POST is recorded.
const fakeClient = {
  auth: {
    getSession: vi.fn(() =>
      Promise.resolve({ data: { session: { access_token: 'aal2-token' } }, error: null }),
    ),
    onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: () => {} } } })),
    mfa: {
      getAuthenticatorAssuranceLevel: vi.fn(() =>
        Promise.resolve({ data: { currentLevel: 'aal2', nextLevel: 'aal2' }, error: null }),
      ),
    },
  },
}
vi.mock('./supabase', () => ({ getSupabase: () => Promise.resolve(fakeClient) }))
vi.mock('./drafts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./drafts')>()),
  POLL_MS: 20,
}))

const API = `${BASE_PATH}/api/admin`
let served: Draft
let posts: { url: string; body: unknown }[]
let answers: Record<string, () => Response>

// The Recipe with pending changes: its live content copied into a Working copy.
function withChanges(): Draft {
  const draft = processedDraft()
  draft.recipe = {
    ...draft.recipe,
    state: 'published',
    slug_editable: false,
    first_published_at: '2026-12-07T06:00:00Z',
    pending_changes: true,
  }
  draft.working_copy!.issues = { must_fix: [], check: [], fyi: [] }
  draft.publish_changes = null
  return draft
}

// The Recipe once published, with no pending changes: live, slug locked, no Working copy.
function live(): Draft {
  const draft = withChanges()
  draft.recipe.pending_changes = false
  draft.working_copy = null
  draft.version = null
  return draft
}

const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  if (url === `${API}/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  if (init?.method === 'POST') {
    posts.push({ url: url.slice(API.length), body: init.body ? JSON.parse(String(init.body)) : null })
    const answer = answers[url.slice(API.length)]
    if (answer) return Promise.resolve(answer())
  }
  if (url === `${API}/recipes/7`) return Promise.resolve(Response.json(served))
  if (url === `${API}/recipes/7/photo`) {
    return Promise.resolve(Response.json({ photo: { large: '/live-1600.webp', small: '/live-600.webp' } }))
  }
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  served = live()
  posts = []
  answers = {}
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function openAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  renderWithQuery(<RouterProvider router={router} />)
  return router
}

const section = (name: string) => within(screen.getByRole('region', { name }))
const found = async (name: string) => within(await screen.findByRole('region', { name }))

test('Edit on a published Recipe opens Review filled from it, with Publish changes', async () => {
  answers['/recipes/7/edit'] = () => {
    served = withChanges()
    return Response.json(served)
  }
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Published')).findByRole('button', { name: 'Edit' }))

  await screen.findByRole('heading', { name: 'Pão de Queijo' })
  expect(posts.map((p) => p.url)).toEqual(['/recipes/7/edit'])
  const pending = section('Pending changes')
  expect(pending.getByText(/Readers see the live Recipe at/)).toHaveTextContent(
    'Readers see the live Recipe at /recipes/pao-de-queijo until you choose "Publish changes".',
  )
  expect(section('Publish changes').getByRole('button', { name: 'Publish changes' })).toBeEnabled()
  expect(screen.queryByRole('region', { name: 'Published' })).not.toBeInTheDocument()
})

test('the recipe page’s Edit link opens pending changes by slug', async () => {
  answers['/slugs/pao-de-queijo/edit'] = () => Response.json({ id: 7 })
  served = withChanges()
  const router = openAt('/recipes/kitchen/edit/pao-de-queijo')

  await screen.findByRole('heading', { name: 'Pão de Queijo' })
  expect(router.state.location.pathname).toBe('/recipes/kitchen/recipes/7')
  expect(posts[0].url).toBe('/slugs/pao-de-queijo/edit')
})

test('an Edit link for an unknown slug says so', async () => {
  answers['/slugs/nope/edit'] = () => Response.json({ detail: 'No such recipe.' }, { status: 404 })
  openAt('/recipes/kitchen/edit/nope')
  expect(await screen.findByText('No such recipe.')).toBeInTheDocument()
})

test('Discard changes drops them after asking; the live Recipe stays', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  const published = served
  served = withChanges()
  answers['/recipes/7/discard'] = () => {
    served = published
    return Response.json(served)
  }
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Pending changes')).findByRole('button', { name: 'Discard changes' }))

  expect(await screen.findByRole('region', { name: 'Published' })).toBeInTheDocument()
  expect(confirm).toHaveBeenCalled()
  expect(posts.map((p) => p.url)).toEqual(['/recipes/7/discard'])
  expect(screen.queryByRole('region', { name: 'Pending changes' })).not.toBeInTheDocument()
})

test('Discard changes does nothing when the Author cancels', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(false)
  served = withChanges()
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Pending changes')).findByRole('button', { name: 'Discard changes' }))

  expect(posts).toEqual([])
  expect(screen.getByRole('region', { name: 'Pending changes' })).toBeInTheDocument()
})

test('Publish changes rewrites stale Revisions first, then the changes go live', async () => {
  served = withChanges()
  answers['/recipes/7/publish'] = () => {
    served = { ...served, publish_changes: { state: 'rewriting', levels: ['beginner', 'expert'], reasons: [] } }
    return Response.json(served, { status: 202 })
  }
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Publish changes')).findByRole('button', { name: 'Publish changes' }))

  expect(await (await found('Publish changes')).findByRole('status')).toHaveTextContent(
    'Rewriting the Beginner and Expert Revisions first; the changes go live when they pass their checks.',
  )
  expect(section('Publish changes').getByRole('button', { name: 'Publishing…' })).toBeDisabled()

  // The background run publishes; the next check sees the Recipe live, with no pending changes.
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

  served = live()
  expect(await screen.findByRole('region', { name: 'Published' })).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Publish changes' })).not.toBeInTheDocument()
  // Then the dialog says the changes went live.
  expect(await screen.findByRole('dialog', { name: 'Your changes to Pão de Queijo are live' })).toBeInTheDocument()
})

test('a rewrite that still fails leaves nothing live and says Needs attention', async () => {
  served = {
    ...withChanges(),
    publish_changes: {
      state: 'needs_attention',
      levels: ['expert'],
      reasons: ['The Expert Revision fails its checks: step 2 lost its warning'],
    },
  }
  openAt('/recipes/kitchen/recipes/7')

  const alert = await (await found('Publish changes')).findByRole('alert')
  expect(alert).toHaveTextContent('Needs attention: nothing went live.')
  expect(within(alert).getByRole('listitem')).toHaveTextContent(
    'The Expert Revision fails its checks: step 2 lost its warning',
  )
  expect(section('Publish changes').getByRole('button', { name: 'Publish changes' })).toBeEnabled()
})

test('Paste starts the pending changes over from new text', async () => {
  served = withChanges()
  answers['/recipes/7/paste'] = () => new Response(null, { status: 202 })
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Pending changes')).findByRole('button', { name: 'Paste new text' }))
  fireEvent.change(section('Pending changes').getByRole('textbox'), { target: { value: 'New recipe text' } })
  fireEvent.click(section('Pending changes').getByRole('button', { name: 'Process again' }))

  await waitFor(() => expect(posts).toEqual([{ url: '/recipes/7/paste', body: { text: 'New recipe text' } }]))
  await waitFor(() => expect(screen.queryByRole('textbox', { name: /New recipe text/ })).not.toBeInTheDocument())
})

test('Paste new text too long to be one recipe says so and is not sent', async () => {
  served = withChanges()
  openAt('/recipes/kitchen/recipes/7')

  fireEvent.click(await (await found('Pending changes')).findByRole('button', { name: 'Paste new text' }))
  fireEvent.change(section('Pending changes').getByRole('textbox'), { target: { value: 'x'.repeat(50_001) } })

  expect(section('Pending changes').getByRole('status')).toHaveTextContent(
    "That's too long to be one recipe: keep it under 50,000 characters.",
  )
  expect(section('Pending changes').getByRole('button', { name: 'Process again' })).toBeDisabled()
  expect(posts).toEqual([])
})

test('a published Recipe\u2019s photo can be replaced only as a pending change', async () => {
  openAt('/recipes/kitchen/recipes/7')
  const livePhoto = await found('Photo')
  expect(await livePhoto.findByRole('img')).toHaveAttribute('src', '/live-600.webp')
  expect(livePhoto.queryByLabelText('Replace photo')).not.toBeInTheDocument()

  answers['/recipes/7/edit'] = () => {
    served = withChanges()
    return Response.json(served)
  }
  fireEvent.click(section('Published').getByRole('button', { name: 'Edit' }))

  await screen.findByRole('region', { name: 'Pending changes' })
  expect(await (await found('Photo')).findByLabelText('Replace photo')).toBeInTheDocument()
})
