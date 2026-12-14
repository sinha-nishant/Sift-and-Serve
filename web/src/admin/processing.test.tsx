import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { clockSeconds, detail, estimateText, nextClock, splitReferences, type Draft } from './drafts'
import { NOTHING_ELSE, processedDraft, recipe, stage } from './testDraft'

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

const processed = processedDraft()
const unprocessed = (processing: Draft['processing']): Draft => ({
  ...NOTHING_ELSE,
  recipe,
  version: 'v0',
  processing,
  working_copy: null,
  lists: null,
  weight_lookups: null,
})
// Processing is done; the weight lookups are still running and haven't added the volume yet.
const lookingUp: Draft = {
  ...processed,
  weight_lookups: stage('running', 'Looking up Tapioca flour (1 of 1)'),
  working_copy: {
    ...processed.working_copy!,
    groups: [
      {
        ...processed.working_copy!.groups[0],
        lines: processed.working_copy!.groups[0].lines.map((line) => ({ ...line, looked_up: [] })),
      },
    ],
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
  renderWithQuery(<RouterProvider router={router} />)
  return router
}

const draftChecks = () =>
  fetchMock.mock.calls.filter(([url]) => url === `${BASE_PATH}/api/admin/recipes/7`).length

test('a paste too long to be one recipe says so and is not sent', async () => {
  renderAt('/recipes/kitchen/new')

  fireEvent.change(await screen.findByRole('textbox'), { target: { value: 'x'.repeat(45_000) } })
  expect(screen.getByRole('status')).toHaveTextContent('45,000 of 50,000 characters.')
  expect(screen.getByRole('button', { name: 'Process my recipe' })).toBeEnabled()

  fireEvent.change(screen.getByRole('textbox'), { target: { value: 'x'.repeat(50_001) } })
  expect(screen.getByRole('status')).toHaveTextContent(
    "That's too long to be one recipe: keep it under 50,000 characters.",
  )
  expect(screen.getByRole('button', { name: 'Process my recipe' })).toBeDisabled()
  expect(posted).toEqual([])
})

test("an API validation error shows its first message, not a bare status", async () => {
  const list = Response.json({ detail: [{ loc: ['body', 'text'], msg: 'Field required' }] }, { status: 422 })
  expect(await detail(list)).toBe('Field required')
  const words = Response.json({ detail: 'Paste a recipe first.' }, { status: 422 })
  expect(await detail(words)).toBe('Paste a recipe first.')
  expect(await detail(new Response('oops', { status: 502 }))).toBe('HTTP 502')
})

test('pasting a recipe processes it and the draft page follows the stage to the draft', async () => {
  drafts = [
    unprocessed(stage('waiting')),
    unprocessed(stage('running', "I'm reading the ingredient list.")),
    unprocessed(stage('running', 'Ingredients: 11 · Links: 4')),
    lookingUp,
    lookingUp,
    processed,
  ]
  const router = renderAt('/recipes/kitchen/new')

  fireEvent.change(await screen.findByRole('textbox'), {
    target: { value: 'Pão de Queijo\n260g Tapioca flour' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Process my recipe' }))

  expect(await screen.findByText('Waiting to start')).toBeInTheDocument()
  expect(posted).toEqual([{ text: 'Pão de Queijo\n260g Tapioca flour' }])
  expect(router.state.location.pathname).toBe('/recipes/kitchen/recipes/7')
  expect(await screen.findByText("I'm reading the ingredient list.")).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Running · 12 s of about 60 s')
  expect(await screen.findByText('Ingredients: 11 · Links: 4')).toBeInTheDocument()

  // Processing is done and its draft shows while the weight lookups run after it.
  expect(await screen.findByText('Looking up Tapioca flour (1 of 1)')).toBeInTheDocument()
  expect(screen.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Done')
  expect(stateOf('Weight lookups')).toHaveTextContent('Running')
  expect(screen.queryByTestId('looked-up')).not.toBeInTheDocument()

  // The finished lookups replace it, with the looked-up value and its source.
  expect(await screen.findByTestId('looked-up')).toHaveTextContent('Looked up: 2¼ cups · source')
  expect(stateOf('Weight lookups')).toHaveTextContent('Done')
  expect(screen.getByRole('link', { name: 'source' })).toHaveAttribute(
    'href',
    'https://example.com/king-arthur',
  )
  expect(screen.getByText('15–18 minutes', { selector: 'button' })).toBeInTheDocument()
  expect(screen.getByText('260 g (2¼ cups)')).toBeInTheDocument()
  expect(screen.getByLabelText('Size of half sheet pan')).toHaveValue('13x18')
  expect(screen.getByText('Missing yield')).toBeInTheDocument()

  // Once the stage is done the page keeps checking, to spot a save from another device; the
  // same version changes nothing on screen.
  const checks = draftChecks()
  await waitFor(() => expect(draftChecks()).toBeGreaterThan(checks + 1))
  expect(screen.queryByText(/Changed on another device/)).not.toBeInTheDocument()
})

test('the seconds clock ticks every second from the stage start, not on each check', async () => {
  // Only the clock's timer and Date are fake: the 20 ms checks keep running for real, and each
  // answers 12 s again, which must not pull the clock back.
  vi.useFakeTimers({ toFake: ['setInterval', 'clearInterval', 'Date'] })
  drafts = [unprocessed(stage('running', 'Reading.'))]
  renderAt('/recipes/kitchen/recipes/7')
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
    unprocessed({
      ...stage('running', 'Again.')!,
      started_at: '2026-12-07T03:45:00+00:00',
      elapsed_seconds: 2,
    }),
  ]
  expect(await screen.findByText('Again.')).toBeInTheDocument()
  expect(screen.getByTestId('stage-state')).toHaveTextContent('Running · 2 s of about 60 s')
})

test('a spinner shows while the stage waits or runs', async () => {
  drafts = [
    unprocessed(stage('waiting')),
    unprocessed(stage('running', 'Reading.')),
    processed,
  ]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByText('Waiting to start')).toBeInTheDocument()
  const spinner = screen.getByTestId('spinner')
  expect(spinner).toHaveAttribute('aria-hidden', 'true')
  expect(await screen.findByText('Reading.')).toBeInTheDocument()
  expect(screen.getByTestId('spinner')).toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.queryByTestId('spinner')).not.toBeInTheDocument()
})

test('a failed stage shows no spinner', async () => {
  drafts = [
    unprocessed(stage('failed', '', "Couldn't reach the AI service.")),
  ]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(screen.queryByTestId('spinner')).not.toBeInTheDocument()
})

test('the draft reopens from its URL after a reload', async () => {
  drafts = [processed]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(screen.getByText(/Bake on/)).toHaveTextContent(
    'Bake on the half sheet pan lined with parchment paper for 15–18 minutes, until lightly golden.',
  )
})

test('a failed stage says what went wrong and checking stops', async () => {
  drafts = [
    unprocessed(stage('failed', '', "Couldn't reach the AI service.")),
  ]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Needs attention')
  // The lookups never start after a failed Processing, and aren't shown.
  expect(screen.queryByRole('region', { name: 'Weight lookups' })).not.toBeInTheDocument()
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(draftChecks()).toBe(1)
})

test('a failed lookups stage keeps the processed draft', async () => {
  const message = 'The weight lookups stopped. Your processed recipe is kept.'
  drafts = [{ ...processed, weight_lookups: stage('failed', '', message) }]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByText(message)).toBeInTheDocument()
  expect(stateOf('Weight lookups')).toHaveTextContent('Needs attention')
  expect(stateOf('Processing')).toHaveTextContent('Done')
  expect(screen.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  // The page keeps checking the processed draft, for saves from another device; the failed
  // lookups stay on screen.
  await new Promise((resolve) => setTimeout(resolve, 100))
  expect(screen.getByText(message)).toBeInTheDocument()

  // Its Retry runs the lookups again, and the page follows them.
  const lookups = screen.getByRole('region', { name: 'Weight lookups' })
  fireEvent.click(within(lookups).getByRole('button', { name: 'Retry' }))
  await waitFor(() =>
    expect(retries).toEqual([`${BASE_PATH}/api/admin/recipes/7/stages/weight_lookups/retry`]),
  )
  drafts = [{ ...processed, weight_lookups: stage('running', 'Looking up Olive oil (1 of 1)') }]
  expect(await screen.findByText('Looking up Olive oil (1 of 1)')).toBeInTheDocument()
  drafts = [processed]
  await waitFor(() => expect(stateOf('Weight lookups')).toHaveTextContent('Done'))
  expect(screen.getByTestId('looked-up')).toHaveTextContent('Looked up: 2¼ cups · source')
})

test('Retry runs a failed stage again and the page follows it to the draft', async () => {
  drafts = [unprocessed(stage('failed', '', "Couldn't reach the AI service."))]
  renderAt('/recipes/kitchen/recipes/7')
  const retry = await screen.findByRole('button', { name: 'Retry' })
  await new Promise((resolve) => setTimeout(resolve, 60))
  expect(draftChecks()).toBe(1) // stopped at the failed stage

  drafts = [unprocessed(stage('waiting')), unprocessed(stage('running', 'Reading the recipe.')), processed]
  fireEvent.click(retry)

  expect(await screen.findByText('Reading the recipe.')).toBeInTheDocument()
  expect(retries).toEqual([`${BASE_PATH}/api/admin/recipes/7/stages/processing/retry`])
  expect(screen.queryByRole('button', { name: 'Retry' })).not.toBeInTheDocument()
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(stateOf('Processing')).toHaveTextContent('Done')
})

test('spent AI credits link to OpenRouter and still offer Retry', async () => {
  const billing = { label: 'Add OpenRouter credits', url: 'https://openrouter.ai/credits' }
  drafts = [unprocessed(stage('failed', '', 'Out of AI credits: add credits on OpenRouter.', billing))]
  renderAt('/recipes/kitchen/recipes/7')
  expect(await screen.findByText('Out of AI credits: add credits on OpenRouter.')).toBeInTheDocument()
  const link = screen.getByRole('link', { name: 'Add OpenRouter credits' })
  expect(link).toHaveAttribute('href', billing.url)
  expect(link).toHaveAttribute('target', '_blank')
  expect(screen.getByRole('button', { name: 'Retry' })).toBeEnabled()
})

test('an unknown draft says so', async () => {
  renderAt('/recipes/kitchen/recipes/999')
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

test('an estimate with a top shows as a range', () => {
  expect(estimateText({ estimate_seconds: 60, estimate_max_seconds: 90 })).toBe('60-90 s')
  expect(estimateText({ estimate_seconds: 20, estimate_max_seconds: null })).toBe('20 s')
  expect(estimateText({ estimate_seconds: 20 })).toBe('20 s')
})
