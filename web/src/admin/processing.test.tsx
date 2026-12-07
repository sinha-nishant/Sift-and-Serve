import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { clockSeconds, nextClock, splitReferences, type Draft } from './drafts'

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
  started_at: state === 'waiting' ? null : '2026-12-07T03:40:00+00:00',
  elapsed_seconds: 12,
  estimate_seconds: 60,
})
const processed: Draft = {
  recipe: { ...recipe, title: 'Pão de Queijo', slug: 'pao-de-queijo' },
  processing: stage('done', 'Ingredients: 11 · Links: 18 · Steps: 8') as Draft['processing'],
  weight_lookups: stage('done', 'Added 1 looked-up amount') as Draft['weight_lookups'],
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
            looked_up: [],
          },
          {
            item: 'Whole milk',
            brand: '',
            amount: '⅞ cup (214 g)',
            prep_note: '',
            substitution_note: '',
            optional: false,
            looked_up: [
              { text: '214 g', source: 'https://example.com/whole-milk', note: 'USDA: 1 cup = 244 g' },
            ],
          },
        ],
      },
    ],
    method: [{ text: 'Bake for {r3}, until lightly golden.', substeps: [] }],
    references: { r3: { kind: 'duration', label: '15–18 minutes' } },
    issues: { must_fix: ['Missing yield'], check: ['New Category proposed: Breads'] },
  },
}
const lookingUp: Draft = {
  ...processed,
  weight_lookups: stage('running', 'Looking up Whole milk (1 of 1)') as Draft['weight_lookups'],
  working_copy: {
    ...processed.working_copy!,
    groups: [{ name: '', lines: [processed.working_copy!.groups[0].lines[0]] }],
  },
}

const stateOf = (name: string) =>
  within(screen.getByRole('region', { name })).getByTestId('stage-state')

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
  if (url.startsWith(`${BASE_PATH}/api/admin/recipes/7/stages/`) && init?.method === 'POST') {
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
  vi.useRealTimers()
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
    { recipe, processing: stage('waiting') as Draft['processing'], weight_lookups: null, working_copy: null },
    {
      recipe,
      processing: stage('running', "I'm reading the ingredient list.") as Draft['processing'],
      weight_lookups: null,
      working_copy: null,
    },
    {
      recipe,
      processing: stage('running', 'Ingredients: 11 · Links: 4') as Draft['processing'],
      weight_lookups: null,
      working_copy: null,
    },
    lookingUp,
    lookingUp,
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
  expect(stateOf('Processing')).toHaveTextContent('Running · 12 s of about 60 s')
  expect(await screen.findByText('Ingredients: 11 · Links: 4')).toBeInTheDocument()

  // Processing is done and its draft shows while the weight lookups run after it.
  expect(await screen.findByText('Looking up Whole milk (1 of 1)')).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Done')
  expect(stateOf('Weight lookups')).toHaveTextContent('Running')

  expect(await screen.findByText('⅞ cup (214 g)')).toBeInTheDocument()
  expect(stateOf('Weight lookups')).toHaveTextContent('Done')
  expect(screen.getByTestId('looked-up')).toHaveTextContent('Looked up: 214 g · source')
  expect(screen.getByRole('link', { name: 'source' })).toHaveAttribute(
    'href',
    'https://example.com/whole-milk',
  )
  expect(screen.getByText('15–18 minutes', { selector: 'span' })).toBeInTheDocument()
  expect(screen.getByText('260 g (2¼ cups)')).toBeInTheDocument()
  expect(screen.getByText(/Base pan/)).toHaveTextContent('half sheet pan (13x18) · Base pan')
  expect(screen.getByText('Missing yield')).toBeInTheDocument()

  // Once the stage is done the page stops checking.
  const checks = draftChecks()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(checks)
})

test('the seconds clock ticks every second from the stage start, not on each check', async () => {
  // Only the clock's timer and Date are fake: the 20 ms checks keep running for real, and each
  // answers 12 s again, which must not pull the clock back.
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
  drafts = [{ recipe, processing: stage('running', 'Reading.') as Draft['processing'], weight_lookups: null, working_copy: null }]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText('Reading.')).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 12 s of about 60 s')

  act(() => vi.advanceTimersByTime(1000))
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 13 s of about 60 s')
  const checks = draftChecks()
  await act(() => new Promise((resolve) => setTimeout(resolve, 100)))
  expect(draftChecks()).toBeGreaterThan(checks + 1)
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 13 s of about 60 s')
  act(() => vi.advanceTimersByTime(3000))
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 16 s of about 60 s')

  // A new run (Retry) starts its own clock.
  drafts = [
    {
      recipe,
      processing: {
        ...stage('running', 'Again.'),
        started_at: '2026-12-07T03:45:00+00:00',
        elapsed_seconds: 2,
      } as Draft['processing'],
      weight_lookups: null,
      working_copy: null,
    },
  ]
  expect(await screen.findByText('Again.')).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 2 s of about 60 s')
})

test('a spinner shows while the stage waits or runs, and holds still under reduced motion', async () => {
  drafts = [
    { recipe, processing: stage('waiting') as Draft['processing'], weight_lookups: null, working_copy: null },
    { recipe, processing: stage('running', 'Reading.') as Draft['processing'], weight_lookups: null, working_copy: null },
    processed,
  ]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText('Waiting to start')).toBeInTheDocument()
  const spinner = screen.getByTestId('spinner')
  // jsdom can't apply media queries: the class is what turns the animation off.
  expect(spinner).toHaveClass('animate-spin', 'motion-reduce:animate-none')
  expect(spinner).toHaveAttribute('aria-hidden', 'true')
  expect(await screen.findByText('Reading.')).toBeInTheDocument()
  expect(screen.getByTestId('spinner')).toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.queryByTestId('spinner')).not.toBeInTheDocument()
})

test('a failed stage shows no spinner', async () => {
  drafts = [
    { recipe, processing: stage('failed', '', "Couldn't reach the AI service.") as Draft['processing'], weight_lookups: null, working_copy: null },
  ]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(screen.queryByTestId('spinner')).not.toBeInTheDocument()
})

test('the draft reopens from its URL after a reload', async () => {
  drafts = [processed]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByText(/Bake for/)).toHaveTextContent('Bake for 15–18 minutes, until lightly golden.')
})

test('a failed stage says what went wrong and checking stops', async () => {
  drafts = [
    {
      recipe,
      processing: stage('failed', '', "Couldn't reach the AI service.") as Draft['processing'],
      weight_lookups: null,
      working_copy: null,
    },
  ]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Needs attention')
  // The lookups never start after a failed Processing, and aren't shown.
  expect(screen.queryByRole('region', { name: 'Weight lookups' })).not.toBeInTheDocument()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(1)
})

test('a failed lookups stage keeps the processed draft', async () => {
  const message = 'The weight lookups stopped. Your processed recipe is kept.'
  drafts = [{ ...processed, weight_lookups: stage('failed', '', message) as Draft['weight_lookups'] }]
  renderAt('/recipes/admin/recipes/7')
  expect(await screen.findByText(message)).toBeInTheDocument()
  expect(stateOf('Weight lookups')).toHaveTextContent('Needs attention')
  expect(stateOf('Processing')).toHaveTextContent('Done')
  expect(screen.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(1)

  // Its Retry runs the lookups again, and the page follows them.
  drafts = [
    { ...processed, weight_lookups: stage('running', 'Looking up Olive oil (1 of 1)') as Draft['weight_lookups'] },
    processed,
  ]
  const lookups = screen.getByRole('region', { name: 'Weight lookups' })
  fireEvent.click(within(lookups).getByRole('button', { name: 'Retry' }))
  expect(await screen.findByText('Looking up Olive oil (1 of 1)')).toBeInTheDocument()
  expect(retries).toEqual([`${BASE_PATH}/api/admin/recipes/7/stages/weight_lookups/retry`])
  await waitFor(() => expect(stateOf('Weight lookups')).toHaveTextContent('Done'))
})

test('Retry runs a failed stage again and the page follows it to the draft', async () => {
  drafts = [
    { recipe, processing: stage('failed', '', "Couldn't reach the AI service.") as Draft['processing'], weight_lookups: null, working_copy: null },
  ]
  renderAt('/recipes/admin/recipes/7')
  const retry = await screen.findByRole('button', { name: 'Retry' })
  await new Promise((resolve) => setTimeout(resolve, 60))
  expect(draftChecks()).toBe(1) // stopped at the failed stage

  drafts = [
    { recipe, processing: stage('waiting') as Draft['processing'], weight_lookups: null, working_copy: null },
    { recipe, processing: stage('running', 'Reading the recipe.') as Draft['processing'], weight_lookups: null, working_copy: null },
    processed,
  ]
  fireEvent.click(retry)

  expect(await screen.findByText('Reading the recipe.')).toBeInTheDocument()
  expect(retries).toEqual([`${BASE_PATH}/api/admin/recipes/7/stages/processing/retry`])
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Done')
})

test('a spent AI budget links to Gateway billing and still offers Retry', async () => {
  const billing = { label: 'Open AI Gateway billing', url: 'https://vercel.com/d?to=%2F%5Bteam%5D%2F%7E%2Fai' }
  drafts = [
    {
      recipe,
      processing: stage('failed', '', 'AI budget reached for this month.', billing) as Draft['processing'],
      weight_lookups: null,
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

test('the clock starts once per run and a check never pulls it back', () => {
  const running = { ...stage('running'), elapsed_seconds: 12 } as NonNullable<Draft['processing']>
  const first = nextClock(undefined, running, 100_000)!
  expect(clockSeconds(first, 100_000)).toBe(12)
  // A later check answers 13 s after only 0.5 s here (rounding): the start stays.
  const later = nextClock(first, { ...running, elapsed_seconds: 13 }, 100_500)!
  expect(later.start).toBe(first.start)
  expect(clockSeconds(later, 0)).toBe(12) // before the next tick: the latest check's time
  expect(clockSeconds(later, 101_000)).toBe(13)
  expect(nextClock(later, stage('done') as Draft['processing'], 102_000)).toBeUndefined()
  expect(nextClock(later, stage('waiting') as Draft['processing'], 102_000)).toBeUndefined()
})
