import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { queryKeys } from '../queryKeys'
import { routes } from '../routes'
import type { Draft } from './drafts'
import type { ListedRecipe } from './recipeStates'
import { processedDraft } from './testDraft'

// The Admin recipe list (#57): each Recipe's state, a "Pending changes" mark and its progress,
// and the state moves. FastAPI is a fake: `listed` is what `GET /recipes` serves, and each POST
// is recorded and answered from `answers`.
const fakeClient = {
  auth: {
    getSession: vi.fn(() =>
      Promise.resolve({ data: { session: { access_token: 'aal2-token' } }, error: null }),
    ),
    signOut: vi.fn(() => Promise.resolve({ error: null })),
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

function recipe(id: number, title: string, fields: Partial<ListedRecipe> = {}): ListedRecipe {
  return {
    id,
    title,
    slug: title.toLowerCase().replace(/\W+/g, '-'),
    state: 'draft',
    first_published_at: null,
    created_at: '2026-12-07T06:00:00Z',
    pending_changes: false,
    progress: null,
    byline: 'A Cook',
    locked: false,
    admin_changed: false,
    ...fields,
  }
}

let listed: ListedRecipe[]
let shelf: ListedRecipe[]
let posts: { url: string; body: unknown }[]
let answers: Record<string, (body: unknown) => Response>
let served: Draft | undefined

const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  const path = url.slice(API.length)
  if (path === '/me') return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  if (init?.method === 'POST') {
    const body: unknown = init.body ? JSON.parse(String(init.body)) : null
    posts.push({ url: path, body })
    const answer = answers[path]
    if (answer) return Promise.resolve(answer(body))
  }
  if (path === '/recipes') return Promise.resolve(Response.json({ recipes: listed, archived: shelf.length }))
  if (path === '/recipes?archived=true') return Promise.resolve(Response.json({ recipes: shelf, archived: shelf.length }))
  if (path === '/recipes/7' && served) return Promise.resolve(Response.json(served))
  if (path === '/storage') return Promise.resolve(Response.json({ used_bytes: 0, limit_bytes: 1e9, warn: false }))
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  listed = []
  shelf = []
  posts = []
  answers = {}
  served = undefined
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

async function row(title: string) {
  const link = await screen.findByRole('link', { name: title })
  return within(link.closest('li')!)
}

// The Recipe as FastAPI answers a move with it.
function moved(recipe: ListedRecipe, fields: Partial<ListedRecipe>) {
  return () => Response.json({ recipe: { ...recipe, ...fields } })
}

test('the list shows each Recipe’s state, pending changes and progress', async () => {
  listed = [
    recipe(1, 'Brownies', { progress: 'processing' }),
    recipe(2, 'Scones', { progress: 'ready_to_review' }),
    recipe(3, 'Pão de Queijo', { progress: 'ready_to_publish' }),
    recipe(4, 'Babka', { state: 'published', pending_changes: true, progress: 'needs_attention' }),
    recipe(5, 'Shortbread', { state: 'unpublished' }),
  ]
  shelf = [recipe(6, 'Old fruitcake', { state: 'archived' })]
  openAt('/recipes/kitchen')

  const brownies = await row('Brownies')
  expect(brownies.getByTestId('state')).toHaveTextContent('Draft')
  expect(brownies.getByTestId('progress')).toHaveTextContent('Processing…')
  expect((await row('Scones')).getByTestId('progress')).toHaveTextContent('Ready to review')
  expect((await row('Pão de Queijo')).getByTestId('progress')).toHaveTextContent('Ready to publish')
  const babka = await row('Babka')
  expect(babka.getByTestId('state')).toHaveTextContent('Published')
  expect(babka.getByText('Pending changes')).toBeInTheDocument()
  expect(babka.getByTestId('progress')).toHaveTextContent('Needs attention')
  const shortbread = await row('Shortbread')
  expect(shortbread.getByTestId('state')).toHaveTextContent('Unpublished')
  expect(shortbread.queryByTestId('progress')).not.toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Brownies' })).toHaveAttribute('href', '/recipes/kitchen/recipes/1')
  // Archived ones only behind the filter.
  expect(screen.queryByRole('link', { name: 'Old fruitcake' })).not.toBeInTheDocument()
  fireEvent.click(screen.getByRole('button', { name: 'Archived (1)' }))
  expect((await row('Old fruitcake')).getByTestId('state')).toHaveTextContent('Archived')
  expect(screen.queryByRole('link', { name: 'Brownies' })).not.toBeInTheDocument()
  // Nothing is ever deleted.
  expect(screen.queryByRole('button', { name: /delete/i })).not.toBeInTheDocument()
})

test('each state offers only its own moves', async () => {
  listed = [
    recipe(1, 'Draft one'),
    recipe(2, 'Live one', { state: 'published' }),
    recipe(3, 'Hidden one', { state: 'unpublished' }),
  ]
  openAt('/recipes/kitchen')

  const names = async (title: string) =>
    (await row(title)).getAllByRole('button').map((b) => b.textContent)
  expect(await names('Draft one')).toEqual(['Archive'])
  expect(await names('Live one')).toEqual(['Unpublish'])
  expect(await names('Hidden one')).toEqual(['Republish', 'Archive'])
})

test('Unpublish asks first, then the Recipe shows unpublished; Republish brings it back in one click', async () => {
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(true)
  const live = recipe(2, 'Brownies', { state: 'published', first_published_at: '2026-12-01T00:00:00Z' })
  listed = [live]
  answers['/recipes/2/unpublish'] = moved(live, { state: 'unpublished' })
  answers['/recipes/2/republish'] = moved(live, { state: 'published' })
  openAt('/recipes/kitchen')

  fireEvent.click((await row('Brownies')).getByRole('button', { name: 'Unpublish' }))
  await waitFor(async () => expect((await row('Brownies')).getByTestId('state')).toHaveTextContent('Unpublished'))
  expect(confirm).toHaveBeenCalled()

  fireEvent.click((await row('Brownies')).getByRole('button', { name: 'Republish' }))
  await waitFor(async () => expect((await row('Brownies')).getByTestId('state')).toHaveTextContent('Published'))
  expect(posts).toEqual([
    { url: '/recipes/2/unpublish', body: null },
    { url: '/recipes/2/republish', body: null },
  ])
})

test('Republish with pending changes asks whether to publish them or what was last live', async () => {
  const hidden = recipe(3, 'Babka', { state: 'unpublished', pending_changes: true })
  listed = [hidden]
  answers['/recipes/3/republish'] = (body) =>
    (body as { with?: string } | null)?.with === 'changes'
      ? Response.json({ recipe: { ...hidden, progress: 'processing' } }, { status: 202 })
      : Response.json({ detail: 'This Recipe has pending changes.', pending_changes: true }, { status: 409 })
  openAt('/recipes/kitchen')

  fireEvent.click((await row('Babka')).getByRole('button', { name: 'Republish' }))
  const choice = within(await screen.findByRole('group', { name: 'Republish' }))
  expect(choice.getByText('This Recipe has pending changes.')).toBeInTheDocument()
  expect(posts).toEqual([])

  fireEvent.click(choice.getByRole('button', { name: 'Publish the changes' }))
  await waitFor(async () => expect((await row('Babka')).getByTestId('progress')).toHaveTextContent('Processing…'))
  expect(posts).toEqual([{ url: '/recipes/3/republish', body: { with: 'changes' } }])
  expect(screen.queryByRole('group', { name: 'Republish' })).not.toBeInTheDocument()
})

test('a Republish the server says has pending changes asks too', async () => {
  const hidden = recipe(3, 'Babka', { state: 'unpublished' })
  listed = [hidden]
  answers['/recipes/3/republish'] = (body) =>
    (body as { with?: string } | null)?.with === 'live'
      ? Response.json({ recipe: { ...hidden, state: 'published', pending_changes: true } })
      : Response.json({ detail: 'This Recipe has pending changes.', pending_changes: true }, { status: 409 })
  openAt('/recipes/kitchen')

  fireEvent.click((await row('Babka')).getByRole('button', { name: 'Republish' }))
  const choice = within(await screen.findByRole('group', { name: 'Republish' }))
  fireEvent.click(choice.getByRole('button', { name: 'Republish what was last live' }))

  await waitFor(async () => expect((await row('Babka')).getByTestId('state')).toHaveTextContent('Published'))
  expect((await row('Babka')).getByText('Pending changes')).toBeInTheDocument()
})

test('Archive moves a Recipe behind the filter; Unarchive brings it back as a draft', async () => {
  const fresh = recipe(1, 'Scones')
  listed = [fresh]
  answers['/recipes/1/archive'] = () => {
    listed = []
    shelf = [{ ...fresh, state: 'archived' }]
    return moved(fresh, { state: 'archived' })()
  }
  answers['/recipes/1/unarchive'] = () => {
    listed = [fresh]
    shelf = []
    return moved(fresh, { state: 'draft' })()
  }
  openAt('/recipes/kitchen')

  fireEvent.click((await row('Scones')).getByRole('button', { name: 'Archive' }))
  await waitFor(() => expect(screen.queryByRole('link', { name: 'Scones' })).not.toBeInTheDocument())

  fireEvent.click(screen.getByRole('button', { name: 'Archived (1)' }))
  fireEvent.click((await row('Scones')).getByRole('button', { name: 'Unarchive' }))
  await waitFor(() => expect(screen.queryByRole('link', { name: 'Scones' })).not.toBeInTheDocument())
  fireEvent.click(screen.getByRole('button', { name: 'Show Recipes' }))
  expect((await row('Scones')).getByTestId('state')).toHaveTextContent('Draft')
})

test('after Unpublish the home page asks for its cards again rather than showing the Recipe', async () => {
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  const live = recipe(2, 'Brownies', { state: 'published', first_published_at: '2026-12-01T00:00:00Z' })
  listed = [live]
  answers['/recipes/2/unpublish'] = moved(live, { state: 'unpublished' })
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/kitchen'] })
  const { client } = renderWithQuery(<RouterProvider router={router} />)
  // The home page's cards, loaded a moment ago in this tab.
  client.setQueryData(queryKeys.recipeCards, { recipes: [], showcase: null })

  fireEvent.click((await row('Brownies')).getByRole('button', { name: 'Unpublish' }))
  await waitFor(async () => expect((await row('Brownies')).getByTestId('state')).toHaveTextContent('Unpublished'))

  const cards = () => fetchMock.mock.calls.filter(([url]) => url === `${BASE_PATH}/api/recipes`).length
  expect(cards()).toBe(0)
  await router.navigate('/')
  await waitFor(() => expect(cards()).toBe(1))
})

test('a refused move says why', async () => {
  listed = [recipe(1, 'Scones', { progress: 'processing' })]
  answers['/recipes/1/archive'] = () =>
    Response.json({ detail: 'Wait for the steps still running to finish, then archive.' }, { status: 409 })
  openAt('/recipes/kitchen')

  fireEvent.click((await row('Scones')).getByRole('button', { name: 'Archive' }))

  expect(await (await row('Scones')).findByRole('alert')).toHaveTextContent('Wait for the steps still running')
})

test('the list checks again while a Recipe is processing', async () => {
  listed = [recipe(1, 'Scones', { progress: 'processing' })]
  openAt('/recipes/kitchen')
  await row('Scones')

  listed = [recipe(1, 'Scones', { progress: 'ready_to_review' })]

  await waitFor(async () => expect((await row('Scones')).getByTestId('progress')).toHaveTextContent('Ready to review'))

  // Nothing is processing now: the checks stop by themselves.
  const asked = () => fetchMock.mock.calls.filter(([url]) => url === `${API}/recipes`).length
  const before = asked()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(asked()).toBe(before)
})

test('an unpublished Recipe’s page offers Edit; an archived one only says it is archived', async () => {
  const draft = processedDraft()
  served = {
    ...draft,
    recipe: { ...draft.recipe, id: 7, state: 'unpublished', slug_editable: false, pending_changes: false },
    working_copy: null,
    version: null,
  }
  answers['/recipes/7/edit'] = () => {
    served = { ...draft, recipe: { ...draft.recipe, id: 7, state: 'unpublished', pending_changes: true } }
    return Response.json(served)
  }
  openAt('/recipes/kitchen/recipes/7')

  const unpublished = within(await screen.findByRole('region', { name: 'Unpublished' }))
  fireEvent.click(unpublished.getByRole('button', { name: 'Edit' }))
  expect(await screen.findByRole('region', { name: 'Pending changes' })).toHaveTextContent('once it is republished')
  expect(posts.map((p) => p.url)).toEqual(['/recipes/7/edit'])
})

test('an unpublished Recipe with pending changes says why its Republish put nothing live', async () => {
  const draft = processedDraft()
  served = {
    ...draft,
    recipe: { ...draft.recipe, id: 7, state: 'unpublished', slug_editable: false, pending_changes: true },
    publish_changes: { state: 'needs_attention', levels: [], reasons: ['The Expert Revision fails its checks'] },
  }
  openAt('/recipes/kitchen/recipes/7')

  const unpublished = within(await screen.findByRole('region', { name: 'Unpublished' }))
  expect(unpublished.getByRole('alert')).toHaveTextContent('The Expert Revision fails its checks')
  expect(unpublished.queryByRole('button', { name: 'Edit' })).not.toBeInTheDocument()
  expect(screen.getByRole('region', { name: 'Pending changes' })).toBeInTheDocument()
})

test('an archived Recipe’s page shows no editor', async () => {
  const draft = processedDraft()
  served = { ...draft, recipe: { ...draft.recipe, id: 7, state: 'archived' } }
  openAt('/recipes/kitchen/recipes/7')

  expect(await screen.findByRole('region', { name: 'Archived' })).toHaveTextContent('Unarchive it')
  expect(screen.queryByRole('heading', { name: 'Pão de Queijo' })).not.toBeInTheDocument()
})
