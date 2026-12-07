import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft } from './drafts'
import { issue, processedDraft } from './testDraft'

// The Issues panel (#45): Must fix blocks Publish, Check asks, FYI informs, and each item takes
// the Author to where it is fixed. FastAPI is a fake, as in review.test.tsx.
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

let served: Draft
let edits: Record<string, unknown>[]
let answer: (edit: Record<string, unknown>) => Response
let publishAnswer: () => Response

function saved(change: (draft: Draft) => void = () => {}): Response {
  const next = structuredClone(served)
  next.version = `v${edits.length + 1}`
  change(next)
  served = next
  return Response.json(next)
}

const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(Response.json({ user_id: 'author', email: 'author@example.com' }))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7/edits` && init?.method === 'POST') {
    const edit = JSON.parse(String(init.body)) as Record<string, unknown>
    edits.push(edit)
    return Promise.resolve(answer(edit))
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7/publish` && init?.method === 'POST') {
    return Promise.resolve(publishAnswer())
  }
  if (url === `${BASE_PATH}/api/admin/recipes/7`) return Promise.resolve(Response.json(served))
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  vi.clearAllMocks()
  served = processedDraft()
  edits = []
  answer = () => saved()
  publishAnswer = () => Response.json({ detail: 'Not Found' }, { status: 404 })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function openDraft() {
  const router = createMemoryRouter(routes, {
    basename: BASE_PATH,
    initialEntries: ['/recipes/admin/recipes/7'],
  })
  render(<RouterProvider router={router} />)
  await screen.findByRole('heading', { name: 'Pão de Queijo' })
}

const section = (name: string) => within(screen.getByRole('region', { name }))
const NOTHING_BLOCKS = 'Nothing blocks Publish.'

test('the panel lists Must fix, Check and FYI, and a Must fix disables Publish and says why', async () => {
  served.working_copy!.issues.fyi = [
    issue('The Expert Revision is stale: step 2 changed after it was written', { field: 'revisions' }),
  ]
  await openDraft()
  const panel = section('Issues')
  expect(panel.getByRole('heading', { name: 'Must fix' })).toBeInTheDocument()
  expect(panel.getByRole('heading', { name: 'Check' })).toBeInTheDocument()
  expect(panel.getByRole('heading', { name: 'FYI' })).toBeInTheDocument()
  expect(panel.getByRole('button', { name: 'Missing yield' })).toBeInTheDocument()
  expect(panel.getByRole('button', { name: 'New Category proposed: Breads' })).toBeInTheDocument()
  expect(
    panel.getByRole('button', { name: 'The Expert Revision is stale: step 2 changed after it was written' }),
  ).toBeInTheDocument()

  const publish = section('Publish')
  expect(publish.getByRole('button', { name: 'Publish' })).toBeDisabled()
  expect(publish.getByText('Fix 1 Must fix item before publishing: Missing yield.')).toBeInTheDocument()
})

test('with nothing to fix, nothing blocks Publish', async () => {
  served.working_copy!.issues = { must_fix: [], check: [], fyi: [] }
  await openDraft()
  expect(section('Issues').getByText('Nothing to fix or check.')).toBeInTheDocument()
  expect(section('Publish').getByText(NOTHING_BLOCKS)).toBeInTheDocument()
})

test('each item takes the Author to the field or Step it concerns', async () => {
  served.working_copy!.issues.check.push(
    issue('Moved from the ingredient list to step 2: “sifted”', { field: 'step', number: 2 }),
    issue('Looked up: Tapioca flour 2¼ cups (King Arthur weight chart)', { field: 'line', id: 'i1' }),
    issue('The Base pan (half sheet pan) has no size', { field: 'equipment', id: 'e1' }),
  )
  await openDraft()
  const panel = section('Issues')

  // The basics are in view mode: the item opens them and goes to the field.
  fireEvent.click(panel.getByRole('button', { name: 'Missing yield' }))
  await waitFor(() => expect(section('Basics').getByLabelText('How many')).toHaveFocus())

  fireEvent.click(panel.getByRole('button', { name: 'New Category proposed: Breads' }))
  await waitFor(() => expect(section('Basics').getByLabelText('Category')).toHaveFocus())

  fireEvent.click(panel.getByRole('button', { name: 'Moved from the ingredient list to step 2: “sifted”' }))
  expect(document.activeElement).toHaveAttribute('id', 'step-2')

  fireEvent.click(panel.getByRole('button', { name: /^Looked up: Tapioca flour/ }))
  expect(document.activeElement).toHaveAttribute('id', 'line-i1')

  fireEvent.click(panel.getByRole('button', { name: 'The Base pan (half sheet pan) has no size' }))
  expect(section('Equipment').getByLabelText('Size of half sheet pan')).toHaveFocus()
})

test('"Remove from list" removes an ingredient no step uses, and "Edit steps" goes to the steps', async () => {
  served.working_copy!.issues.must_fix = [
    issue('Milk is listed but no step uses it', { field: 'line', id: 'i2' }, ['remove_line', 'edit_steps']),
  ]
  answer = () =>
    saved((d) => {
      d.working_copy!.groups[0].lines = d.working_copy!.groups[0].lines.filter((l) => l.id !== 'i2')
      d.working_copy!.issues.must_fix = []
    })
  await openDraft()
  const panel = section('Issues')
  expect(section('Publish').getByRole('button', { name: 'Publish' })).toBeDisabled()

  fireEvent.click(panel.getByRole('button', { name: 'Edit steps' }))
  expect(screen.getByRole('region', { name: 'Your steps (Hobbyist)' })).toHaveFocus()

  fireEvent.click(panel.getByRole('button', { name: 'Remove from list' }))
  await waitFor(() => expect(edits).toEqual([{ op: 'remove_line', id: 'i2' }]))
  expect(await section('Publish').findByText(NOTHING_BLOCKS)).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Edit Milk' })).not.toBeInTheDocument()
})

test('a refused "Remove from list" says why', async () => {
  served.working_copy!.issues.must_fix = [
    issue('Milk is listed but no step uses it', { field: 'line', id: 'i2' }, ['remove_line', 'edit_steps']),
  ]
  answer = () =>
    Response.json({ detail: 'Milk is used by Hobbyist step 1. Edit those steps first.' }, { status: 409 })
  await openDraft()
  fireEvent.click(section('Issues').getByRole('button', { name: 'Remove from list' }))
  expect(
    await section('Issues').findByText('Milk is used by Hobbyist step 1. Edit those steps first.'),
  ).toBeInTheDocument()
})

test('"Add to list" opens the new item form with the equipment named', async () => {
  served.working_copy!.issues.check = [
    issue('Equipment not on the list: stand mixer', { field: 'equipment' }, ['add_to_list'], 'stand mixer'),
  ]
  await openDraft()
  fireEvent.click(section('Issues').getByRole('button', { name: 'Add to list' }))
  const form = within(screen.getByRole('form', { name: 'New item for the list' }))
  expect(form.getByLabelText('Name')).toHaveValue('stand mixer')
  expect(form.getByLabelText('Name')).toHaveFocus()

  fireEvent.click(form.getByLabelText('Another tool'))
  fireEvent.click(form.getByRole('button', { name: 'Add to this recipe' }))
  await waitFor(() =>
    expect(edits).toEqual([{ op: 'add_equipment', new: { name: 'stand mixer', type: 'other', size: '' } }]),
  )
})

test('Publish makes the draft live and links to the Reader page', async () => {
  served.working_copy!.issues = { must_fix: [], check: [], fyi: [] }
  publishAnswer = () => {
    const live = structuredClone(served)
    live.recipe = { ...live.recipe, state: 'published', slug_editable: false, first_published_at: '2026-12-07T06:00:00Z' }
    live.working_copy = null
    served = live
    return Response.json(live)
  }
  await openDraft()

  fireEvent.click(section('Publish').getByRole('button', { name: 'Publish' }))

  const published = within(await screen.findByRole('region', { name: 'Published' }))
  expect(published.getByRole('link')).toHaveAttribute('href', `/recipes/${served.recipe.slug}`)
  expect(screen.queryByRole('region', { name: 'Publish' })).not.toBeInTheDocument()
})

test('a refused Publish lists what still blocks it', async () => {
  served.working_copy!.issues = { must_fix: [], check: [], fyi: [] }
  publishAnswer = () =>
    Response.json(
      {
        detail: 'Fix these before publishing.',
        reasons: ["The Beginner version hasn't been written", 'The Expert version is still being written'],
      },
      { status: 409 },
    )
  await openDraft()

  fireEvent.click(section('Publish').getByRole('button', { name: 'Publish' }))

  const alert = await section('Publish').findByRole('alert')
  expect(alert).toHaveTextContent('Fix these before publishing.')
  expect(within(alert).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    "The Beginner version hasn't been written",
    'The Expert version is still being written',
  ])
  expect(section('Publish').getByRole('button', { name: 'Publish' })).toBeEnabled()
})
