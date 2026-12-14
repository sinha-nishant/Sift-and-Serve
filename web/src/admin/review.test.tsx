import type { Editor } from '@tiptap/core'
import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Draft } from './drafts'
import { issue, processedDraft } from './testDraft'

// Review (#44): the Author edits the processed draft. FastAPI is a fake: the 5 s check serves
// `served`, and each edit is recorded and answered by `answer`.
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
let answer: (edit: Record<string, unknown>) => Response | Promise<Response>

// A saved edit: the draft with a new version (and whatever the test changes).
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
  if (url === `${BASE_PATH}/api/admin/recipes/7`) return Promise.resolve(Response.json(served))
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

// jsdom has no layout; ProseMirror and the picker's positioning ask for some.
const noRects = () => Object.assign([] as unknown as DOMRectList, { item: () => null })
Range.prototype.getClientRects = noRects
Range.prototype.getBoundingClientRect = () => new DOMRect()
document.elementFromPoint = () => null

beforeEach(() => {
  vi.clearAllMocks()
  served = processedDraft()
  edits = []
  answer = () => saved()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

async function openDraft() {
  const router = createMemoryRouter(routes, {
    basename: BASE_PATH,
    initialEntries: ['/recipes/kitchen/recipes/7'],
  })
  renderWithQuery(<RouterProvider router={router} />)
  await screen.findByRole('heading', { name: 'Pão de Queijo' })
}

const section = (name: string) => within(screen.getByRole('region', { name }))

// A field with links (prep note, Substitution note, step) is a TipTap editor, loaded on demand;
// TipTap hangs its Editor on the element it edits.
async function linkedField(scope: ReturnType<typeof within>, name: string) {
  // The first load of TipTap takes a while in jsdom.
  const element = await scope.findByRole('textbox', { name }, { timeout: 10_000 })
  return { element, editor: (element as HTMLElement & { editor: Editor }).editor }
}

// What the Author typed, as the editor saw it ("{r1}" for a chip).
const typed = (editor: Editor, text: string) => act(() => void editor.chain().focus('end').insertContent(text).run())

// The basics show as they are until the Author opens them with Edit.
function editBasics() {
  const basics = section('Basics')
  fireEvent.click(basics.getByRole('button', { name: 'Edit basics' }))
  return basics
}

// ---------- Basics ----------

test('the basics show as they are until Edit, and Cancel keeps them', async () => {
  await openDraft()
  const basics = section('Basics')
  expect(basics.queryByLabelText('Title')).not.toBeInTheDocument()
  expect(basics.getByText('Pão de Queijo')).toBeInTheDocument()
  expect(basics.getByText('Breads (new, joins the list at Publish)')).toBeInTheDocument()

  editBasics()
  fireEvent.change(basics.getByLabelText('Title'), { target: { value: 'Cheese Bread' } })
  fireEvent.click(basics.getByRole('button', { name: 'Cancel' }))
  expect(basics.queryByLabelText('Title')).not.toBeInTheDocument()
  editBasics()
  expect(basics.getByLabelText('Title')).toHaveValue('Pão de Queijo')
  expect(edits).toEqual([])
})

test('the basics are saved: title, yield, headnote, category and slug', async () => {
  await openDraft()
  const basics = editBasics()

  fireEvent.change(basics.getByLabelText('Title'), { target: { value: 'Cheese Bread' } })
  fireEvent.change(basics.getByLabelText('How many'), { target: { value: '24' } })
  fireEvent.change(basics.getByLabelText('Unit, one'), { target: { value: 'roll' } })
  // There is no plural to type: it is worked out from the unit.
  expect(basics.queryByLabelText('Unit, more than one')).not.toBeInTheDocument()
  fireEvent.change(basics.getByLabelText(/Headnote/), { target: { value: 'From São Paulo.' } })
  fireEvent.change(basics.getByLabelText('Category'), { target: { value: '__new' } })
  fireEvent.change(basics.getByLabelText('New category name'), { target: { value: 'Snacks' } })
  fireEvent.change(basics.getByLabelText(/Slug/), { target: { value: 'cheese-bread' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))

  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0]).toEqual({
    op: 'basics',
    title: 'Cheese Bread',
    headnote: 'From São Paulo.',
    yield: { quantity: 24, unit: 'roll', unit_plural: 'rolls', kind: 'pieces' },
    category: { new: 'Snacks' },
    slug: 'cheese-bread',
    total_minutes: 40,
    active_minutes: 20,
  })
  // A saved edit closes the form.
  await waitFor(() => expect(basics.queryByLabelText('Title')).not.toBeInTheDocument())

  editBasics()
  fireEvent.change(basics.getByLabelText('How many'), { target: { value: '6' } })
  fireEvent.change(basics.getByLabelText('Unit, one'), { target: { value: 'pastry' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(2))
  expect(edits[1].yield).toEqual({ quantity: 6, unit: 'pastry', unit_plural: 'pastries', kind: 'pieces' })
})

test('the total and active times are filled in with the basics; a blank one is sent as null', async () => {
  await openDraft()
  const basics = editBasics()
  fireEvent.change(basics.getByLabelText('Total time'), { target: { value: '90' } })
  fireEvent.change(basics.getByLabelText('Active time'), { target: { value: '' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0]).toMatchObject({ op: 'basics', total_minutes: 90, active_minutes: null })
})

test('a category is picked from the list, and the proposed one is kept as it is', async () => {
  await openDraft()
  const basics = editBasics()
  expect(basics.getByLabelText('Category')).toHaveDisplayValue('Breads (new, joins the list at Publish)')

  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0].category).toEqual({ new: 'Breads' })

  await waitFor(() => expect(basics.queryByLabelText('Category')).not.toBeInTheDocument())
  editBasics()
  fireEvent.change(basics.getByLabelText('Category'), { target: { value: 'id:2' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(2))
  expect(edits[1].category).toEqual({ id: 2 })
  expect(edits[1].yield).toBeNull()
})

test('a slug clash suggests a free one', async () => {
  answer = () =>
    Response.json(
      { detail: 'Another Recipe has the slug “brownies”.', suggestion: 'brownies-2' },
      { status: 409 },
    )
  await openDraft()
  const basics = editBasics()
  fireEvent.change(basics.getByLabelText(/Slug/), { target: { value: 'brownies' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))

  expect(await basics.findByRole('alert')).toHaveTextContent('Another Recipe has the slug “brownies”.')
  fireEvent.click(basics.getByRole('button', { name: 'Use brownies-2' }))
  expect(basics.getByLabelText(/Slug/)).toHaveValue('brownies-2')
})

test('the slug is not offered once the Recipe has been published', async () => {
  served.recipe.slug_editable = false
  await openDraft()
  expect(section('Basics').queryByLabelText(/Slug/)).not.toBeInTheDocument()
})

// ---------- Equipment ----------

test('linked equipment and the Base pan cannot be removed, and say why', async () => {
  await openDraft()
  const equipment = section('Equipment')

  const parchment = equipment.getByRole('button', { name: 'Remove parchment paper' })
  expect(parchment).toBeDisabled()
  expect(parchment).toHaveAttribute(
    'title',
    'Linked from Hobbyist step 2, Beginner step 3. Edit those first.',
  )
  const pan = equipment.getByRole('button', { name: 'Remove half sheet pan' })
  expect(pan).toBeDisabled()
  expect(pan.getAttribute('title')).toMatch(/Base pan can’t be removed/)

  fireEvent.click(equipment.getByRole('button', { name: 'Remove sieve' }))
  await waitFor(() => expect(edits).toEqual([{ op: 'remove_equipment', id: 'e3' }]))
})

test('the Base pan can be switched to No pan', async () => {
  await openDraft()
  const equipment = section('Equipment')
  expect(within(equipment.getByLabelText('Base pan')).getByRole('option', { name: 'No pan' })).toBeInTheDocument()
  fireEvent.change(equipment.getByLabelText('Base pan'), { target: { value: 'none' } })
  await waitFor(() => expect(edits).toEqual([{ op: 'base_pan', id: 'none' }]))
})

test('"Add equipment…" offers the rest of the list, and a new item for the list', async () => {
  await openDraft()
  const equipment = section('Equipment')
  const add = equipment.getByLabelText('Add equipment')
  const options = within(add)
    .getAllByRole('option')
    .map((o) => o.textContent)
  expect(options).toEqual(['Add equipment…', 'square pan', 'cooling rack', 'New item for the list…'])

  fireEvent.change(add, { target: { value: '16' } })
  await waitFor(() => expect(edits).toEqual([{ op: 'add_equipment', equipment_id: 16 }]))

  fireEvent.change(equipment.getByLabelText('Add equipment'), { target: { value: '__new' } })
  const form = within(screen.getByRole('form', { name: 'New item for the list' }))
  fireEvent.change(form.getByLabelText('Name'), { target: { value: 'tart pan' } })
  fireEvent.click(form.getByLabelText('A pan'))
  fireEvent.change(form.getByLabelText('Pan size'), { target: { value: '10 inch' } })
  fireEvent.click(form.getByRole('button', { name: 'Add to this Recipe' }))
  await waitFor(() => expect(edits).toHaveLength(2))
  expect(edits[1]).toEqual({
    op: 'add_equipment',
    new: { name: 'tart pan', type: 'shaped_pan', size: '10 inch' },
  })
  await waitFor(() =>
    expect(screen.queryByRole('form', { name: 'New item for the list' })).not.toBeInTheDocument(),
  )
})

test('a pan size select sends the new size', async () => {
  served.working_copy!.equipment.push({
    id: 'e9',
    name: 'square pan',
    size: '',
    type: 'shaped_pan',
    new: false,
    is_base_pan: false,
    proposed: false,
    linked_from: [],
  })
  await openDraft()
  fireEvent.change(section('Equipment').getByLabelText('Size of square pan'), {
    target: { value: '9x9' },
  })
  await waitFor(() => expect(edits).toEqual([{ op: 'resize_equipment', id: 'e9', size: '9x9' }]))
})

// ---------- Ingredients ----------

test('a looked-up value shows its source, and an ingredient line is edited', async () => {
  await openDraft()
  const ingredients = section('Ingredients')
  expect(ingredients.getByTestId('looked-up')).toHaveTextContent('Looked up: 2¼ cups · source')
  expect(ingredients.getByRole('link', { name: 'source' })).toHaveAttribute(
    'href',
    'https://example.com/king-arthur',
  )

  fireEvent.click(ingredients.getByRole('button', { name: 'Edit Tapioca flour' }))
  const form = within(screen.getByRole('form', { name: 'Edit Tapioca flour' }))
  // In the form, the looked-up value is marked until the Author changes it.
  expect(form.getByText('looked up: King Arthur weight chart')).toBeInTheDocument()
  fireEvent.change(form.getByLabelText('Weight (g), amount'), { target: { value: '250' } })
  const prep = await linkedField(form, 'Prep note (optional)')
  typed(prep.editor, 'sifted')
  fireEvent.click(form.getByRole('button', { name: 'Save ingredient' }))

  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0]).toEqual({
    op: 'line',
    id: 'i1',
    item: 'Tapioca flour',
    item_plural: 'Tapioca flour',
    brand: '',
    prep_note: 'sifted',
    substitution_note: '',
    no_measure_phrase: '',
    optional: false,
    primary: 'weight',
    measures: [
      { kind: 'weight', min: 250, max: 250, unit: 'g', unit_plural: 'g' },
      { kind: 'volume', min: 2.25, max: 2.25, unit: 'cup', unit_plural: 'cups' },
    ],
  })
  await waitFor(() =>
    expect(screen.queryByRole('form', { name: 'Edit Tapioca flour' })).not.toBeInTheDocument(),
  )
}, 15_000) // many edits in one test: slow when the whole suite runs at once

test('the ingredient form says which fields are required, and the amount placeholder is a list', async () => {
  await openDraft()
  fireEvent.click(section('Ingredients').getByRole('button', { name: 'Edit Tapioca flour' }))
  const form = within(screen.getByRole('form', { name: 'Edit Tapioca flour' }))
  expect(form.getByLabelText('Item (required)')).toBeRequired()
  for (const label of ['Brand', 'Amount placeholder']) {
    expect(form.getByLabelText(`${label} (optional)`)).not.toBeRequired()
  }
  for (const label of ['Prep note', 'Substitution note']) {
    const { element } = await linkedField(form, `${label} (optional)`)
    expect(element).not.toBeRequired()
    expect(element).toHaveAttribute('aria-multiline', 'false')
  }
  expect(form.queryByLabelText('Instead of an amount')).not.toBeInTheDocument()

  const placeholder = form.getByLabelText('Amount placeholder (optional)')
  const options = within(placeholder)
    .getAllByRole('option')
    .map((o) => o.textContent)
  expect(options).toEqual([
    'None',
    'to taste',
    'as needed',
    'for dusting',
    'for greasing',
    'for garnish',
    'for serving',
    'a pinch',
    'a dash',
    'Other…',
  ])
  // Taking the amounts away for a line like "to taste".
  for (const label of ['Weight (g), amount', 'Volume, amount']) {
    fireEvent.change(form.getByLabelText(label), { target: { value: '' } })
  }
  fireEvent.change(placeholder, { target: { value: 'for dusting' } })
  fireEvent.click(form.getByRole('button', { name: 'Save ingredient' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0]).toMatchObject({ no_measure_phrase: 'for dusting', measures: [], primary: 'none' })

  fireEvent.click(section('Ingredients').getByRole('button', { name: 'Edit Tapioca flour' }))
  const again = within(screen.getByRole('form', { name: 'Edit Tapioca flour' }))
  fireEvent.change(again.getByLabelText('Amount placeholder (optional)'), { target: { value: '__other' } })
  fireEvent.change(again.getByLabelText('Your own amount placeholder'), { target: { value: 'a handful' } })
  fireEvent.click(again.getByRole('button', { name: 'Save ingredient' }))
  await waitFor(() => expect(edits).toHaveLength(2))
  expect(edits[1].no_measure_phrase).toBe('a handful')
})

// ---------- Hobbyist Steps ----------

test('a chip’s target and fraction are changed', async () => {
  await openDraft()
  const steps = section('Your steps (Hobbyist)')
  fireEvent.click(steps.getByRole('button', { name: 'tapioca flour' }))
  const form = within(screen.getByRole('form', { name: 'Link tapioca flour' }))
  fireEvent.change(form.getByLabelText('points to'), { target: { value: 'i2' } })
  fireEvent.change(form.getByLabelText('amount used'), { target: { value: '0.5' } })
  fireEvent.click(form.getByRole('button', { name: 'Save link' }))
  await waitFor(() =>
    expect(edits).toEqual([{ op: 'reference', id: 'r1', target: 'i2', fraction: 0.5 }]),
  )
})

test('a time chip’s value is changed', async () => {
  await openDraft()
  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: '15–18 minutes' }))
  const form = within(screen.getByRole('form', { name: 'Link 15–18 minutes' }))
  fireEvent.change(form.getByLabelText('Minutes'), { target: { value: '' } })
  expect(form.getByRole('button', { name: 'Save link' })).toBeDisabled()
  fireEvent.change(form.getByLabelText('Minutes'), { target: { value: '20' } })
  fireEvent.change(form.getByLabelText('up to'), { target: { value: '22' } })
  fireEvent.click(form.getByRole('button', { name: 'Save link' }))
  await waitFor(() => expect(edits).toEqual([{ op: 'reference', id: 'r3', min: 20, max: 22 }]))
})

test('a fixed amount’s words are edited with its value', async () => {
  const steps = served.working_copy!.method
  steps[1].text = 'Add {r9} to a saucepan.'
  served.working_copy!.references.r9 = {
    kind: 'fixed_amount', label: '1–2 cups of water', target: '', fraction: 0, min: 1, max: 2, convection: 0,
    unit: 'cups of water',
  }
  await openDraft()
  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: '1–2 cups of water' }))
  const form = within(screen.getByRole('form', { name: 'Link 1–2 cups of water' }))
  expect(form.getByLabelText('then the words')).toHaveValue('cups of water')
  fireEvent.change(form.getByLabelText('then the words'), { target: { value: 'cups of hot water' } })
  fireEvent.click(form.getByRole('button', { name: 'Save link' }))
  await waitFor(() =>
    expect(edits).toEqual([{ op: 'reference', id: 'r9', min: 1, max: 2, unit: 'cups of hot water' }]),
  )
})

test('step text is edited with its links as chips, and a refused save says why', async () => {
  answer = (edit) =>
    String(edit.text).includes('{r99}')
      ? Response.json({ detail: 'That would break the recipe (undefined placeholders: r99).' }, { status: 422 })
      : saved((d) => {
          d.working_copy!.method[0].text = String(edit.text)
          d.working_copy!.issues.check = [issue('Stray digits: step 1: Whisk 2 minutes', { field: 'step', number: 1 })]
        })
  await openDraft()
  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: 'Edit step 1' }))
  const form = within(screen.getByRole('form', { name: 'Edit step 1' }))
  const step = await linkedField(form, 'Step 1')
  // Chips, not "{r1}"; and no legend of placeholders.
  expect(step.element).toHaveTextContent('Whisk the tapioca flour into the milk.')
  expect(step.element.querySelectorAll('[data-type="reference"]')).toHaveLength(2)
  expect(form.queryByText(/\{r\d+\}/)).not.toBeInTheDocument()
  expect(form.queryByText(/Links:/)).not.toBeInTheDocument()

  // Saved untouched, the text is exactly as it was.
  fireEvent.click(form.getByRole('button', { name: 'Save step' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0]).toEqual({ op: 'step', number: 1, text: 'Whisk the {r1} into the {r2}.', substeps: [] })

  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: 'Edit step 1' }))
  const again = within(await screen.findByRole('form', { name: 'Edit step 1' }))
  const editing = await linkedField(again, 'Step 1')
  act(() => void editing.editor.commands.clearContent(true))
  typed(editing.editor, 'Whisk {r99}.')
  fireEvent.click(again.getByRole('button', { name: 'Save step' }))
  expect(await again.findByRole('alert')).toHaveTextContent('undefined placeholders: r99')

  fireEvent.click(again.getByRole('button', { name: 'Add a sub-step' }))
  typed((await linkedField(again, 'Step 1.1')).editor, 'No lumps.')
  act(() => void editing.editor.commands.clearContent(true))
  typed(editing.editor, 'Whisk the {r1} 2 minutes.')
  fireEvent.click(again.getByRole('button', { name: 'Save step' }))
  await waitFor(() => expect(edits).toHaveLength(3))
  expect(edits[2]).toEqual({
    op: 'step',
    number: 1,
    text: 'Whisk the {r1} 2 minutes.',
    substeps: ['No lumps.'],
  })
  // The checks reran on save.
  expect(await screen.findByText('Stray digits: step 1: Whisk 2 minutes')).toBeInTheDocument()
})

test('"@" lists the links by kind in plain words; typing filters, and Enter or a click adds a chip', async () => {
  await openDraft()
  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: 'Edit step 2' }))
  const form = within(screen.getByRole('form', { name: 'Edit step 2' }))
  const { element, editor } = await linkedField(form, 'Step 2')

  typed(editor, ' Cool on the @')
  const list = await screen.findByRole('listbox', { name: 'Links' })
  expect(within(list).getAllByRole('option').map((o) => o.textContent)).toEqual([
    '260 g (2¼ cups) Tapioca flour',
    '1 cup Milk',
    '13x18 half sheet pan',
    'parchment paper',
    '15–18 minutes',
  ])
  for (const heading of ['Ingredients', 'Equipment', 'Times']) expect(within(list).getByText(heading)).toBeInTheDocument()

  typed(editor, 'sheet')
  await waitFor(() => expect(within(list).getAllByRole('option')).toHaveLength(1))
  fireEvent.keyDown(element, { key: 'Enter' })
  await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())

  // "/" works too; a click picks.
  typed(editor, 'for /')
  fireEvent.click(await screen.findByRole('option', { name: '15–18 minutes' }))
  await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())

  // Nothing matches: the list says so, and that new links aren't made here.
  typed(editor, '/zzz')
  expect(await screen.findByText(/Nothing matches “zzz”/)).toBeInTheDocument()
  fireEvent.keyDown(element, { key: 'Escape' })
  await waitFor(() => expect(screen.queryByRole('listbox')).not.toBeInTheDocument())

  fireEvent.click(form.getByRole('button', { name: 'Save step' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0].text).toBe(
    'Bake on the {r4} lined with {r5} for {r3}, until lightly golden. Cool on the {r4} for {r3} /zzz',
  )
})

test('a chip is one piece: Backspace takes it whole, a click says what it links to, and undo brings it back', async () => {
  await openDraft()
  fireEvent.click(section('Your steps (Hobbyist)').getByRole('button', { name: 'Edit step 1' }))
  const form = within(screen.getByRole('form', { name: 'Edit step 1' }))
  const { element, editor } = await linkedField(form, 'Step 1')
  const chips = () => element.querySelectorAll('[data-type="reference"]')

  fireEvent.click(element.querySelector('[data-id="r2"]')!)
  expect(form.getByRole('status')).toHaveTextContent('milk links to 1 cup Milk (Ingredients)')
  fireEvent.click(form.getByRole('button', { name: 'Close' }))
  expect(form.queryByRole('status')).not.toBeInTheDocument()

  let milk = -1
  editor.state.doc.descendants((node, pos) => {
    if (node.attrs.id === 'r2') milk = pos
  })

  // The cursor just after the milk chip; Backspace takes the whole chip.
  act(() => void editor.commands.setTextSelection(milk + 1))
  fireEvent.keyDown(element, { key: 'Backspace' })
  expect(chips()).toHaveLength(1)
  expect(element).toHaveTextContent('Whisk the tapioca flour into the .')
  act(() => void editor.commands.undo())
  expect(chips()).toHaveLength(2)

  fireEvent.click(form.getByRole('button', { name: 'Save step' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0].text).toBe('Whisk the {r1} into the {r2}.')
})

test('pasted text comes in plain, its placeholders as chips; a note stays one line', async () => {
  await openDraft()
  fireEvent.click(section('Ingredients').getByRole('button', { name: 'Edit Milk' }))
  const form = within(screen.getByRole('form', { name: 'Edit Milk' }))
  const { editor } = await linkedField(form, 'Substitution note (optional)')
  const paste = (text: string) =>
    act(() => {
      const event = { clipboardData: { getData: (type: string) => (type === 'text/plain' ? text : '<b>bold</b>') } }
      editor.view.someProp('handlePaste', (f) => f(editor.view, event as unknown as ClipboardEvent, editor.state.selection.content()))
    })
  act(() => void editor.commands.focus('end'))
  paste('or use {r1}\n and {r9}')
  fireEvent.click(form.getByRole('button', { name: 'Save ingredient' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  expect(edits[0].substitution_note).toBe('or use {r1} and {r9}')
  expect(editor.getHTML()).not.toContain('<b>')
})

test('a "new" category that is on the list already shows as that Category once saved', async () => {
  answer = () =>
    saved((d) => {
      d.working_copy!.category = { name: 'Cookies', is_new: false }
    })
  await openDraft()
  const basics = editBasics()
  fireEvent.change(basics.getByLabelText('Category'), { target: { value: '__new' } })
  fireEvent.change(basics.getByLabelText('New category name'), { target: { value: 'cookies' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(basics.getByText('Cookies')).toBeInTheDocument())
})

// ---------- one Working copy, many devices ----------

test('when two saves overlap, a late older answer does not replace the newer one', async () => {
  let releaseSlow: () => void = () => {}
  answer = (edit) => {
    if (edit.op === 'base_pan') {
      const old = saved((d) => {
        d.working_copy!.no_pan = true
      })
      return new Promise((resolve) => {
        releaseSlow = () => resolve(old)
      })
    }
    return saved((d) => {
      d.working_copy!.no_pan = true
      d.working_copy!.equipment = d.working_copy!.equipment.filter((e) => e.id !== 'e3')
    })
  }
  await openDraft()
  const equipment = section('Equipment')
  fireEvent.change(equipment.getByLabelText('Base pan'), { target: { value: 'none' } })
  await waitFor(() => expect(edits).toHaveLength(1))
  // The sieve's × is busy-disabled while the Equipment section saves, so the newer save comes
  // from another section: the basics.
  editBasics()
  fireEvent.click(section('Basics').getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(2))
  await waitFor(() => expect(equipment.queryByRole('button', { name: 'Remove sieve' })).not.toBeInTheDocument())

  releaseSlow()
  await new Promise((resolve) => setTimeout(resolve, 80))
  expect(equipment.queryByRole('button', { name: 'Remove sieve' })).not.toBeInTheDocument()
  expect(screen.queryByText('Changed on another device — reload')).not.toBeInTheDocument()
})

test('a save from another device shows "Changed on another device — reload"', async () => {
  await openDraft()
  // The page's own save moves the version without the warning.
  editBasics()
  fireEvent.click(section('Basics').getByRole('button', { name: 'Save basics' }))
  await waitFor(() => expect(edits).toHaveLength(1))
  await new Promise((resolve) => setTimeout(resolve, 80))
  expect(screen.queryByText('Changed on another device — reload')).not.toBeInTheDocument()

  // Another device saves.
  served = { ...structuredClone(served), version: 'elsewhere' }
  served.working_copy!.title = 'Pão de Queijo (phone)'
  expect(await screen.findByText('Changed on another device — reload')).toBeInTheDocument()
  // What the Author is looking at isn't replaced under them.
  expect(screen.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: 'Reload' }))
  expect(await screen.findByRole('heading', { name: 'Pão de Queijo (phone)' })).toBeInTheDocument()
  expect(screen.queryByText('Changed on another device — reload')).not.toBeInTheDocument()
  expect(section('Basics').getByText('Pão de Queijo (phone)')).toBeInTheDocument()
})
