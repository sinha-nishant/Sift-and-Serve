import { fireEvent, screen, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft, Revision } from './drafts'
import { processedDraft, stage } from './testDraft'

// Rewrite and Revision notes (#47): "Rewrite" on one level, with an optional instruction that is
// saved as a note for that level; the notes are listed under it, to edit or remove. The Author
// never types a Revision's text. FastAPI is a fake that serves the draft's states in turn.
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
const revision: Revision = {
  method: [{ number: 1, text: 'Whisk the {r1} into the {r2} until smooth.', substeps: [] }],
  new_references: [],
  references: {},
  sources: [],
  checks: [],
  stale: false,
}
const written: Draft = {
  ...base,
  working_copy: { ...base.working_copy!, issues: { must_fix: [], check: [], fyi: [] } },
  beginner: stage('done'),
  expert: stage('done'),
  revisions: { beginner: revision, expert: revision },
  revision_notes: { beginner: [], expert: [] },
}
const sift = { id: 11, text: "Don't tell them to sift the flour." }
const light = { id: 12, text: 'Mention the oven light.' }
const withNotes: Draft = { ...written, revision_notes: { beginner: [sift, light], expert: [] } }
const rewritingBeginner: Draft = {
  ...withNotes,
  beginner: stage('running', 'Looking up common mistakes…'),
}

// Served until the page sends a change; then `drafts` in turn (the last one stays).
let before: Draft = written
let drafts: Draft[] = []
let answer: Draft = written
const requests: { method: string; path: string; body: unknown }[] = []
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  const method = init?.method ?? 'GET'
  if (method !== 'GET') {
    const body = typeof init?.body === 'string' ? (JSON.parse(init.body) as unknown) : null
    requests.push({ method, path: url.replace(`${BASE_PATH}/api/admin`, ''), body })
    if (method === 'POST') return Promise.resolve(Response.json({ id: 7 }, { status: 202 }))
    return Promise.resolve(Response.json(answer))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7`) {
    const next = requests.length === 0 ? before : drafts.length > 1 ? drafts.shift()! : drafts[0]
    return Promise.resolve(Response.json(next))
  }
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  requests.length = 0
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

test('Rewrite on one level sends its instruction, and the note is listed under that level', async () => {
  before = written
  drafts = [rewritingBeginner]
  renderDraft()

  const beginner = await screen.findByTestId('revision-beginner')
  fireEvent.change(within(beginner).getByLabelText(/Instruction for the Beginner rewrite/), {
    target: { value: 'Mention the oven light.' },
  })
  fireEvent.click(within(beginner).getByRole('button', { name: 'Rewrite Beginner' }))

  expect(await within(beginner).findByText('Writing the Beginner Revision…')).toBeInTheDocument()
  expect(requests).toEqual([
    { method: 'POST', path: '/recipes/7/revisions/beginner', body: { instruction: 'Mention the oven light.' } },
  ])
  // Expert is untouched and can still be rewritten on its own.
  const expert = screen.getByTestId('revision-expert')
  expect(within(expert).getByRole('button', { name: 'Rewrite Expert' })).toBeEnabled()

  drafts = [withNotes]
  const notes = await screen.findByRole('region', { name: 'Beginner notes' })
  expect(within(notes).getByText("Don't tell them to sift the flour.")).toBeInTheDocument()
  expect(within(notes).getByText('Mention the oven light.')).toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Expert notes' })).not.toBeInTheDocument()
  expect(await within(beginner).findByRole('button', { name: 'Rewrite Beginner' })).toBeEnabled()
})

test('a note can be edited and removed', async () => {
  before = withNotes
  renderDraft()
  drafts = [withNotes]
  const notes = await screen.findByRole('region', { name: 'Beginner notes' })
  const [first] = within(notes).getAllByRole('listitem')
  fireEvent.click(within(first).getByRole('button', { name: 'Edit' }))
  fireEvent.change(within(first).getByRole('textbox'), { target: { value: "Don't sift anything." } })
  answer = { ...withNotes, revision_notes: { beginner: [{ ...sift, text: "Don't sift anything." }, light], expert: [] } }
  drafts = [answer]
  fireEvent.click(within(first).getByRole('button', { name: 'Save note' }))

  await vi.waitFor(() => expect(within(notes).queryByRole('textbox')).toBeNull())
  expect(within(notes).getByText("Don't sift anything.")).toBeInTheDocument()
  expect(requests).toEqual([
    { method: 'PUT', path: '/recipes/7/revision-notes/11', body: { text: "Don't sift anything." } },
  ])

  answer = { ...withNotes, revision_notes: { beginner: [{ ...sift, text: "Don't sift anything." }], expert: [] } }
  drafts = [answer]
  const second = within(notes).getAllByRole('listitem')[1]
  fireEvent.click(within(second).getByRole('button', { name: 'Remove' }))

  await vi.waitFor(() => expect(within(notes).queryByText('Mention the oven light.')).not.toBeInTheDocument())
  expect(requests[1]).toEqual({ method: 'DELETE', path: '/recipes/7/revision-notes/12', body: null })
})

test('there is no way to type a Revision’s text', async () => {
  before = withNotes
  renderDraft()

  const beginner = await screen.findByTestId('revision-beginner')
  // The only text boxes are the instruction (and a note, once its Edit is pressed).
  expect(within(beginner).getAllByRole('textbox')).toEqual([
    within(beginner).getByLabelText(/Instruction for the Beginner rewrite/),
  ])
  expect(within(screen.getByTestId('revision-expert')).getAllByRole('textbox')).toHaveLength(1)
})

test('a Must fix keeps a level from being rewritten', async () => {
  before = { ...withNotes, working_copy: base.working_copy }
  renderDraft()

  const beginner = await screen.findByTestId('revision-beginner')
  expect(within(beginner).getByRole('button', { name: 'Rewrite Beginner' })).toBeDisabled()
})
