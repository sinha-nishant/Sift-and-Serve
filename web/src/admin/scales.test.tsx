import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft, Scale } from './drafts'
import { NOTHING_ELSE } from './testDraft'

// The Scales step on a processed draft. FastAPI is a fake: the draft, then what each PUT answers.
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

const noOverrides = { pan: null, bake_time: null, oven_temperature: null, stale: [] }
const scale = (overrides: Partial<Scale>): Scale => ({
  factor: 1,
  label: '1×',
  available: true,
  reason: '',
  untested_warning: false,
  pan: '8×8 square pan',
  opening_note: '',
  yield: '16 brownies',
  bake_time: '27–30 minutes',
  oven_temperature: '350°F (180°C)',
  groups: [{ name: '', lines: [{ item: 'Egg', amount: '3 large', hint: '' }] }],
  overrides: null,
  ...overrides,
})
const half = scale({
  factor: 0.5,
  label: '½×',
  available: false,
  reason: 'No standard pan fits half this recipe',
  pan: null,
  yield: '8 brownies',
  groups: [{ name: '', lines: [{ item: 'Egg', amount: '1½ large', hint: 'whisk 2, use 75 g' }] }],
  overrides: noOverrides,
})
const double = scale({
  factor: 2,
  label: '2×',
  untested_warning: true,
  pan: '9×13 rectangular pan',
  yield: '32 brownies',
  overrides: noOverrides,
})
const draft = (scales: Scale[]): Draft => ({
  ...NOTHING_ELSE,
  recipe: { id: 7, title: 'Brownies', slug: 'brownies', state: 'draft', slug_editable: true, first_published_at: null, pending_changes: false },
  version: 'v1',
  lists: null,
  processing: {
    state: 'done',
    progress: '',
    error: null,
    started_at: '2026-12-07T03:40:00+00:00',
    elapsed_seconds: 60,
    estimate_seconds: 60,
    estimate_max_seconds: null,
    error_link: null,
    can_retry: false,
  },
  weight_lookups: null,
  working_copy: null,
  scales: {
    scales,
    pan_options: [
      { name: 'square pan', size: '8x8' },
      { name: 'loaf pan', size: '9x5' },
    ],
    no_pan: false,
  },
})

let answers: Draft[] = []
const puts: { url: string; body: unknown }[] = []
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer aal2-token')
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7`) {
    return Promise.resolve(Response.json(draft([half, scale({}), double])))
  }
  if (url.startsWith(`${BASE_PATH}/api/admin/recipes/7/scales/`) && init?.method === 'PUT') {
    puts.push({ url, body: JSON.parse(String(init.body)) })
    return Promise.resolve(Response.json(answers.shift()))
  }
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  puts.length = 0
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderDraft() {
  const router = createMemoryRouter(routes, {
    basename: BASE_PATH,
    initialEntries: ['/recipes/kitchen/recipes/7'],
  })
  renderWithQuery(<RouterProvider router={router} />)
}

const card = async (label: string) => screen.findByRole('article', { name: `Scale ${label}` })

test('the Scales step shows ½×, 1× and 2× as computed', async () => {
  renderDraft()
  const halfCard = await card('½×')
  expect(within(halfCard).getByTestId('scale-status')).toHaveTextContent('Unavailable')
  expect(within(halfCard).getByText('No standard pan fits half this recipe')).toBeInTheDocument()
  expect(within(halfCard).getByText(/1½ large/).closest('li')).toHaveTextContent(
    '1½ large Egg: whisk 2, use 75 g',
  )
  const doubleCard = await card('2×')
  expect(within(doubleCard).getByTestId('scale-status')).toHaveTextContent(
    'Pan changes: Readers see “not tested”',
  )
  expect(within(doubleCard).getByText('9×13 rectangular pan')).toBeInTheDocument()
  expect(within(doubleCard).getByText('32 brownies')).toBeInTheDocument()
  // 1× takes no overrides.
  expect(within(await card('1×')).queryByRole('form')).toBeNull()
})

test('the Author overrides a scale and the page shows the recomputed scale', async () => {
  answers = [
    draft([
      scale({
        ...half,
        available: true,
        reason: '',
        pan: '9×5 loaf pan',
        bake_time: '30–35 minutes',
        overrides: {
          pan: { name: 'loaf pan', size: '9x5', count: 1 },
          bake_time: { min: 30, max: 35 },
          oven_temperature: null,
          stale: [],
        },
      }),
      scale({}),
      double,
    ]),
  ]
  renderDraft()
  const form = within(await card('½×')).getByRole('form', { name: 'Overrides for ½×' })
  fireEvent.change(within(form).getByLabelText('Pan'), { target: { value: '1' } })
  fireEvent.change(within(form).getByLabelText('Shortest bake time'), { target: { value: '30' } })
  fireEvent.change(within(form).getByLabelText('Longest bake time'), { target: { value: '35' } })
  fireEvent.click(within(form).getByRole('button', { name: 'Save overrides' }))

  expect(await within(await card('½×')).findByText('Your overrides: no warning')).toBeInTheDocument()
  expect(puts).toEqual([
    {
      url: `${BASE_PATH}/api/admin/recipes/7/scales/half`,
      body: {
        pan: { name: 'loaf pan', size: '9x5', count: 1 },
        bake_time: { min: 30, max: 35 },
        oven_temperature: null,
      },
    },
  ])
  expect(within(await card('½×')).getByText('9×5 loaf pan')).toBeInTheDocument()
  expect(within(await card('½×')).getByText('30–35 minutes')).toBeInTheDocument()
})

test('an override whose computed value changed is flagged', async () => {
  answers = []
  const stale = scale({
    ...double,
    untested_warning: false,
    overrides: { ...noOverrides, bake_time: { min: 32, max: 36 }, stale: ['bake_time'] },
  })
  fetchMock.mockImplementationOnce(() =>
    Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' })),
  )
  fetchMock.mockImplementationOnce(() =>
    Promise.resolve(Response.json(draft([half, scale({}), stale]))),
  )
  renderDraft()
  const doubleCard = await card('2×')
  expect(
    within(doubleCard).getByText(
      'What this overrides has changed since you set it. Check it and save again.',
    ),
  ).toBeInTheDocument()
  expect(within(doubleCard).getByLabelText('Shortest bake time')).toHaveValue('32')
})

test('saving the same overrides again leaves the form usable', async () => {
  answers = [draft([half, scale({}), double])]
  renderDraft()
  const form = within(await card('2×')).getByRole('form', { name: 'Overrides for 2×' })
  const button = within(form).getByRole('button', { name: 'Save overrides' })
  fireEvent.click(button)
  await waitFor(() => expect(puts).toHaveLength(1))
  await waitFor(() => expect(button).toBeEnabled())
})

test('a bad bake time is caught before saving', async () => {
  renderDraft()
  const form = within(await card('2×')).getByRole('form', { name: 'Overrides for 2×' })
  fireEvent.change(within(form).getByLabelText('Shortest bake time'), { target: { value: '40' } })
  fireEvent.change(within(form).getByLabelText('Longest bake time'), { target: { value: '30' } })
  fireEvent.click(within(form).getByRole('button', { name: 'Save overrides' }))
  expect(await within(form).findByRole('alert')).toHaveTextContent(
    "The longest bake time can't be shorter than the shortest.",
  )
  expect(puts).toEqual([])
})
