import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft } from './drafts'
import type { Milestone, MilestoneList } from './milestones'
import { processedDraft } from './testDraft'

// Milestones (#58): the Author lists a Recipe's Milestones, views one in full and restores it as
// pending changes. FastAPI is a fake; each POST is recorded.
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

const API = `${BASE_PATH}/api/admin`
let list: MilestoneList
let posts: { path: string; body: unknown }[]
let refuseRestore = false

function restored(): Draft {
  const draft = processedDraft()
  draft.recipe = {
    ...draft.recipe,
    state: 'published',
    slug_editable: false,
    first_published_at: '2026-12-07T06:00:00Z',
    pending_changes: true,
  }
  draft.working_copy!.issues = { must_fix: [], check: [], fyi: [] }
  return draft
}

function milestone(): Milestone {
  const copy = restored().working_copy!
  const { issues: _issues, ...content } = copy
  return {
    milestone: { number: 1, published_at: '2026-12-07T06:00:00Z' },
    content: { ...content, category: { name: 'Breads, renamed', is_new: false } },
    revisions: {
      beginner: {
        method: [{ number: 1, text: 'Heat the oven slowly, for {r40}.', substeps: [] }],
        new_references: ['r40'],
        references: { r40: { kind: 'duration', label: '10 minutes' } },
        sources: [{ url: 'https://example.com/tips', title: 'Tips' }],
        checks: [],
        stale: false,
      },
      expert: {
        method: [{ number: 1, text: 'Heat the oven.', substeps: [] }],
        new_references: [],
        references: {},
        sources: [],
        checks: [],
        stale: false,
      },
    },
    scales: [0.5, 1, 2].map((factor) => ({
      factor,
      label: { 0.5: '½×', 1: '1×', 2: '2×' }[factor]!,
      available: true,
      reason: '',
      untested_warning: false,
      pan: factor === 2 ? '9×13 pan' : '8×8 pan',
      opening_note: '',
      yield: `${16 * factor} brownies`,
      bake_time: factor === 2 ? '35–40 min' : '25 min',
      oven_temperature: '350°F (175°C)',
      groups: [{ name: '', lines: [{ item: 'Flour', amount: `${100 * factor} g`, hint: '' }] }],
      overrides:
        factor === 2 ? { pan: null, bake_time: { min: 35, max: 40 }, oven_temperature: null, stale: [] } : null,
    })),
    photo: { large: 'https://cdn.test/photos/first-1600.webp', small: 'https://cdn.test/photos/first-600.webp' },
  }
}

async function restoreButton(): Promise<HTMLElement> {
  const button = await screen.findByRole('button', { name: 'Restore as pending changes' })
  await waitFor(() => expect(button).toBeEnabled())
  return button
}

const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  const path = url.slice(API.length)
  if (path === '/me') return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  if (init?.method === 'POST') {
    posts.push({ path, body: init.body ? JSON.parse(String(init.body)) : null })
    if (path === '/recipes/7/milestones/1/restore') {
      if (refuseRestore) {
        return Promise.resolve(Response.json({ detail: 'This replaces your pending changes.' }, { status: 409 }))
      }
      return Promise.resolve(Response.json(restored()))
    }
  }
  if (path === '/recipes/7/milestones') return Promise.resolve(Response.json(list))
  if (path === '/recipes/7/milestones/1') return Promise.resolve(Response.json(milestone()))
  if (path === '/recipes/7') return Promise.resolve(Response.json(restored()))
  if (path === '/recipes/7/photo') return Promise.resolve(Response.json({ photo: null }))
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  posts = []
  refuseRestore = false
  list = {
    recipe: { id: 7, title: 'Brownies', slug: 'brownies', state: 'published', pending_changes: false },
    milestones: [
      { number: 2, published_at: '2026-12-07T08:00:00Z', title: 'Fudgier brownies', by_the_admin: false },
      { number: 1, published_at: '2026-12-07T06:00:00Z', title: 'Brownies', by_the_admin: false },
    ],
  }
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

function openAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

test('Milestones are listed with number and date, newest first', async () => {
  openAt('/recipes/kitchen/recipes/7/milestones')

  const listed = within(await screen.findByRole('list', { name: 'Milestones' }))
  const items = listed.getAllByRole('listitem')
  expect(items.map((item) => within(item).getByRole('link').textContent)).toEqual(['Milestone 2', 'Milestone 1'])
  expect(items[1]).toHaveTextContent('2026')
  expect(within(items[1]).getByRole('link')).toHaveAttribute('href', '/recipes/kitchen/recipes/7/milestones/1')
})

test('viewing a Milestone shows every level, the scales, the Equipment, the photo and the Category', async () => {
  openAt('/recipes/kitchen/recipes/7/milestones/1')

  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByText('Breads, renamed')).toBeInTheDocument()
  expect(screen.getByRole('img')).toHaveAttribute('src', 'https://cdn.test/photos/first-1600.webp')
  for (const level of ['Hobbyist', 'Beginner', 'Expert']) {
    expect(screen.getByRole('region', { name: `${level} steps` })).toBeInTheDocument()
  }
  expect(within(screen.getByRole('region', { name: 'Beginner steps' })).getByText('10 minutes')).toBeInTheDocument()
  expect(within(screen.getByRole('region', { name: 'Equipment' })).getAllByRole('listitem').length).toBeGreaterThan(0)
  const double = within(screen.getByRole('group', { name: 'Scale 2×' }))
  expect(double.getByText('Bake: 35–40 min')).toBeInTheDocument()
  expect(double.getByText('Your overrides apply at this scale.')).toBeInTheDocument()
})

test('restoring with no pending changes makes them and opens Review, without a warning', async () => {
  const confirm = vi.spyOn(window, 'confirm')
  const router = openAt('/recipes/kitchen/recipes/7/milestones/1')

  fireEvent.click(await restoreButton())

  await screen.findByRole('region', { name: 'Pending changes' })
  expect(posts).toEqual([{ path: '/recipes/7/milestones/1/restore', body: { replace_pending: false } }])
  expect(confirm).not.toHaveBeenCalled()
  expect(router.state.location.pathname).toBe('/recipes/kitchen/recipes/7')
})

test('restoring over pending changes warns first, and Cancel keeps them', async () => {
  list.recipe.pending_changes = true
  const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
  openAt('/recipes/kitchen/recipes/7/milestones/1')
  const button = await restoreButton()
  expect(screen.getByRole('region', { name: 'Restore' })).toHaveTextContent('This replaces your pending changes.')

  fireEvent.click(button)
  expect(confirm).toHaveBeenCalledWith('This replaces your pending changes. Restore this Milestone?')
  expect(posts).toEqual([])

  fireEvent.click(button)
  await screen.findByRole('region', { name: 'Pending changes' })
  expect(posts).toEqual([{ path: '/recipes/7/milestones/1/restore', body: { replace_pending: true } }])
})

test('pending changes made elsewhere meanwhile are kept, and the next Restore warns', async () => {
  refuseRestore = true
  const confirm = vi.spyOn(window, 'confirm').mockReturnValue(false)
  openAt('/recipes/kitchen/recipes/7/milestones/1')
  const button = await restoreButton()

  fireEvent.click(button)

  expect(await screen.findByRole('alert')).toHaveTextContent('You have pending changes now. Restore again to replace them.')
  fireEvent.click(button)
  expect(confirm).toHaveBeenCalledTimes(1)
  expect(posts).toHaveLength(1)
})

test('an archived Recipe’s Milestone can be viewed but not restored', async () => {
  list.recipe.state = 'archived'
  openAt('/recipes/kitchen/recipes/7/milestones/1')

  expect(await screen.findByText('Only a published or unpublished Recipe can restore a Milestone.')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Restore as pending changes' })).not.toBeInTheDocument()
})

test('a published Recipe’s page links to its Milestones', async () => {
  openAt('/recipes/kitchen/recipes/7')

  const link = await screen.findByRole('link', { name: 'Milestones' })
  expect(link).toHaveAttribute('href', '/recipes/kitchen/recipes/7/milestones')
})
