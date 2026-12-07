import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { splitReferences, type Draft } from './drafts'

// The Author is signed in with TOTP; FastAPI is a fake that serves the draft's stages in turn.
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
// Check every 20 ms instead of 5 s, so the test sees several checks.
vi.mock('./drafts', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./drafts')>()),
  POLL_MS: 20,
}))

const recipe = { id: 7, title: 'New recipe', slug: 'new-recipe-1a2b', state: 'draft' }
const stage = (
  state: string,
  progress = '',
  error: string | null = null,
  error_link: { label: string; url: string } | null = null,
) => ({
  state,
  progress,
  error,
  error_link,
  can_retry: state === 'failed',
  elapsed_seconds: 12,
  estimate_seconds: 60,
})
const processed: Draft = {
  recipe: { ...recipe, title: 'Pão de Queijo', slug: 'pao-de-queijo' },
  processing: stage('done', 'Ingredients: 11 · Links: 18 · Steps: 8') as Draft['processing'],
  working_copy: {
    title: 'Pão de Queijo',
    headnote: '',
    yield: '',
    category: { name: 'Breads', is_new: true },
    times: [{ kind: 'bake', text: '15–18 minutes' }],
    equipment: [
      { name: 'half sheet pan', size: '13x18', type: 'shaped_pan', is_base_pan: true, proposed: false },
      { name: 'parchment paper', size: '', type: 'other', is_base_pan: false, proposed: false },
    ],
    no_pan: false,
    groups: [
      {
        name: '',
        lines: [
          {
            item: 'Tapioca flour',
            brand: '',
            amount: '260 g (2¼ cups)',
            prep_note: '',
            substitution_note: '',
            optional: false,
          },
        ],
      },
    ],
    method: [{ text: 'Bake for {r3}, until lightly golden.', substeps: [] }],
    references: { r3: { kind: 'duration', label: '15–18 minutes' } },
    issues: { must_fix: ['Missing yield'], check: ['New Category proposed: Breads'] },
  },
}

let drafts: Draft[] = []
const posted: unknown[] = []
const retries: string[] = []
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer aal2-token')
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  if (url === `${BASE_PATH}/api/admin/recipes` && init?.method === 'POST') {
    posted.push(JSON.parse(String(init.body)))
    return Promise.resolve(Response.json({ id: 7 }, { status: 202 }))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7/stages/processing/retry` && init?.method === 'POST') {
    retries.push(url)
    return Promise.resolve(Response.json({ id: 7 }, { status: 202 }))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7`) {
    const next = drafts.length > 1 ? drafts.shift()! : drafts[0]
    return Promise.resolve(Response.json(next))
  }
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  posted.length = 0
  retries.length = 0
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

const draftChecks = () =>
  fetchMock.mock.calls.filter(([url]) => url === `${BASE_PATH}/api/admin/recipes/7`).length

test('pasting a recipe processes it and the draft page follows the stage to the draft', async () => {
  drafts = [
    { recipe, processing: stage('waiting') as Draft['processing'], working_copy: null },
    {
      recipe,
      processing: stage('running', "I'm reading the ingredient list.") as Draft['processing'],
      working_copy: null,
    },
    { recipe, processing: stage('running', 'Ingredients: 11 · Links: 4') as Draft['processing'], working_copy: null },
    processed,
  ]
  const router = renderAt('/recipes/admin/new')

  fireEvent.change(await screen.findByRole('textbox'), {
    target: { value: 'Pão de Queijo\n260g Tapioca flour' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Process my recipe' }))

  expect(await screen.findByText('Waiting to start')).toBeInTheDocument()
  expect(posted).toEqual([{ text: 'Pão de Queijo\n260g Tapioca flour' }])
  expect(router.state.location.pathname).toBe('/recipes/admin/recipes/7')
  expect(await screen.findByText("I'm reading the ingredient list.")).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 12 s of about 60 s')
  expect(await screen.findByText('Ingredients: 11 · Links: 4')).toBeInTheDocument()

  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Done')
  expect(screen.getByText('15–18 minutes', { selector: 'span' })).toBeInTheDocument()
  expect(screen.getByText('260 g (2¼ cups)')).toBeInTheDocument()
  expect(screen.getByText(/Base pan/)).toHaveTextContent('half sheet pan (13x18) · Base pan')
  expect(screen.getByText('Missing yield')).toBeInTheDocument()

  // Once the stage is done the page stops checking.
  const checks = draftChecks()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(checks)
})

test('the draft reopens from its URL after a reload', async () => {
  drafts = [processed]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByText(/Bake for/)).toHaveTextContent('Bake for 15–18 minutes, until lightly golden.')
})

test('a failed stage says what went wrong and checking stops', async () => {
  drafts = [
    { recipe, processing: stage('failed', '', "Couldn't reach the AI service.") as Draft['processing'], working_copy: null },
  ]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Needs attention')
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(1)
})

test('Retry runs a failed stage again and the page follows it to the draft', async () => {
  drafts = [
    { recipe, processing: stage('failed', '', "Couldn't reach the AI service.") as Draft['processing'], working_copy: null },
  ]
  renderAt('/recipes/admin/recipes/7')
  const retry = await screen.findByRole('button', { name: 'Retry' })
  await new Promise((resolve) => setTimeout(resolve, 60))
  expect(draftChecks()).toBe(1) // stopped at the failed stage

  drafts = [
    { recipe, processing: stage('waiting') as Draft['processing'], working_copy: null },
    { recipe, processing: stage('running', 'Reading the recipe.') as Draft['processing'], working_copy: null },
    processed,
  ]
  fireEvent.click(retry)

  expect(await screen.findByText('Reading the recipe.')).toBeInTheDocument()
  expect(retries).toEqual([`${BASE_PATH}/api/admin/recipes/7/stages/processing/retry`])
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Done')
})

test('a spent AI budget links to Gateway billing and still offers Retry', async () => {
  const billing = { label: 'Open AI Gateway billing', url: 'https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai' }
  drafts = [
    {
      recipe,
      processing: stage('failed', '', 'AI budget reached for this month.', billing) as Draft['processing'],
      working_copy: null,
    },
  ]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText('AI budget reached for this month.')).toBeInTheDocument()
  const link = screen.getByRole('link', { name: 'Open AI Gateway billing' })
  expect(link).toHaveAttribute('href', billing.url)
  expect(link).toHaveAttribute('target', '_blank')
  expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled()
})

test('an unknown draft says so', async () => {
  renderAt('/recipes/admin/recipes/999')
  await waitFor(() => expect(screen.getByRole('alert')).toHaveTextContent('Not Found'))
})

test('placeholders split into text and References', () => {
  const refs = { r1: { kind: 'temperature', label: '400°F (200°C)' } }
  expect(splitReferences('Preheat oven to {r1}.', refs)).toEqual([
    'Preheat oven to ',
    { ref: 'r1', reference: refs.r1 },
    '.',
  ])
  expect(splitReferences('{r9} stays', refs)).toEqual(['{r9} stays'])
})
