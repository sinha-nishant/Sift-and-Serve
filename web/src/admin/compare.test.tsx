import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft, Revision } from './drafts'
import { processedDraft, stage } from './testDraft'

// Compare Levels (#46): from Review, the Author has Beginner and Expert written in parallel,
// follows both stages, retries only a failed one, and compares the three Levels. FastAPI is a
// fake that serves the draft's states in turn.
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

const base = processedDraft()
const reviewed: Draft = {
  ...base,
  working_copy: { ...base.working_copy!, issues: { must_fix: [], check: [], fyi: [] } },
  beginner: null,
  expert: null,
  revisions: {},
}

const beginnerRevision: Revision = {
  method: [
    { number: 1, text: 'Whisk the {r1} into the {r2} until smooth.', substeps: [] },
    {
      number: 2,
      text: 'Bake on the {r4} lined with {r5} for {r3}.',
      substeps: ['Check after {r6}: the tops should be lightly golden.'],
    },
  ],
  new_references: ['r6'],
  references: { r6: { kind: 'duration', label: '12 minutes' } },
  sources: [{ url: 'https://example.com/pao', title: 'Pão de queijo tips' }],
  checks: [],
  stale: false,
}
const expertRevision: Revision = {
  method: [{ number: 1, text: 'Whisk {r1} into {r2}. Bake on {r4} with {r5}, {r3}.', substeps: [] }],
  new_references: [],
  references: {},
  sources: [],
  checks: ['Missing links: none'],
  stale: false,
}

const writing: Draft = { ...reviewed, beginner: stage('running', 'Looking up common mistakes…'), expert: stage('running') }
const beginnerFailed: Draft = {
  ...reviewed,
  beginner: stage('failed', '', "Couldn't reach the AI service."),
  expert: stage('done'),
  revisions: { expert: expertRevision },
}
const bothDone: Draft = {
  ...reviewed,
  beginner: stage('done'),
  expert: stage('done'),
  revisions: { beginner: beginnerRevision, expert: expertRevision },
  working_copy: {
    ...reviewed.working_copy!,
    issues: {
      must_fix: [],
      check: [
        { text: 'Expert Revision: Missing links: none', target: { field: 'revisions' }, actions: [], name: '' },
      ],
      fyi: [],
    },
  },
}

let drafts: Draft[] = []
const posts: string[] = []
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  if (init?.method === 'POST') {
    posts.push(url.replace(`${BASE_PATH}/api/admin`, ''))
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
  posts.length = 0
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

const stateOf = (name: string) =>
  within(screen.getByRole('region', { name })).getByTestId('stage-state')

test('from Review both Revisions are written in parallel and compared beside Hobbyist', async () => {
  drafts = [reviewed, reviewed, writing, writing, bothDone]
  renderDraft()

  fireEvent.click(await screen.findByRole('button', { name: 'Write Beginner and Expert Revisions' }))

  expect(await screen.findByText('Looking up common mistakes…')).toBeInTheDocument()
  expect(posts).toEqual(['/recipes/7/revisions'])
  expect(stateOf('Beginner Revision')).toHaveTextContent('Running')
  expect(stateOf('Expert Revision')).toHaveTextContent('Running')

  const beginner = await screen.findByTestId('revision-beginner')
  expect(stateOf('Beginner Revision')).toHaveTextContent('Done')
  expect(stateOf('Expert Revision')).toHaveTextContent('Done')
  expect(within(beginner).getByText(/until smooth/)).toBeInTheDocument()
  // The time Beginner added is highlighted; Hobbyist's own References aren't.
  const added = beginner.querySelectorAll('[data-new-reference]')
  expect([...added].map((el) => el.textContent)).toEqual(['✦12 minutes'])
  expect(within(beginner).getByRole('link', { name: 'Pão de queijo tips' })).toHaveAttribute(
    'href',
    'https://example.com/pao',
  )
  const compare = screen.getByRole('region', { name: 'Compare Levels' })
  expect(within(compare).getByRole('heading', { name: 'Hobbyist (yours)' })).toBeInTheDocument()
  expect(within(screen.getByTestId('revision-expert')).getByText('Missing links: none')).toBeInTheDocument()
  expect(screen.getByText('Expert Revision: Missing links: none')).toBeInTheDocument()
})

test('only the failed Revision offers its own Retry, and the other is kept', async () => {
  drafts = [beginnerFailed]
  renderDraft()

  const retry = await screen.findByRole('button', { name: 'Retry Beginner' })
  expect(screen.queryByRole('button', { name: 'Retry Expert' })).not.toBeInTheDocument()
  expect(screen.getByText("Couldn't reach the AI service.")).toBeInTheDocument()
  expect(within(screen.getByTestId('revision-expert')).getByText(/Whisk/)).toBeInTheDocument()
  expect(within(screen.getByTestId('revision-beginner')).getByText('Not written yet.')).toBeInTheDocument()

  fireEvent.click(retry)
  await screen.findByRole('button', { name: 'Retry Beginner' })
  expect(posts).toEqual(['/recipes/7/stages/beginner/retry'])
})

test('a Must fix keeps a failed Revision from being retried', async () => {
  drafts = [{ ...beginnerFailed, working_copy: base.working_copy }]
  renderDraft()

  expect(await screen.findByRole('button', { name: 'Retry Beginner' })).toBeDisabled()
  const row = screen.getByRole('region', { name: 'Beginner Revision' })
  expect(within(row).getByText('Fix the items marked “Must fix” first.')).toBeInTheDocument()
})

test('a Must fix keeps the Revisions from being written', async () => {
  drafts = [{ ...reviewed, working_copy: base.working_copy }]
  renderDraft()

  expect(await screen.findByRole('button', { name: 'Write Beginner and Expert Revisions' })).toBeDisabled()
  expect(screen.getByText('Fix the items marked “Must fix” first.')).toBeInTheDocument()
})
