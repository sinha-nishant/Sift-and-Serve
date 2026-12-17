import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { TurnstileApi } from '../admin/Turnstile'
import { processedDraft } from '../admin/testDraft'
import type { DemoConfig, DemoRun, DemoStage } from './demo'

// /recipes/demo: the demo's settings, a Turnstile token per run and per rewrite, the x of 5
// count, a run shown as it goes, the Author's editor on it, and "Rewrite with my edits".
// `fetch` and `window.turnstile` are fakes.

type Options = Parameters<TurnstileApi['render']>[1]
let widget: Options | undefined
let widgets: Options[] = []
const turnstile = {
  render: vi.fn((_container: HTMLElement, options: Options) => {
    widget = options
    widgets.push(options)
    return `widget-${widgets.length}`
  }),
  reset: vi.fn(),
  remove: vi.fn(),
}

const stage = (state: DemoStage['state'], extra: Partial<DemoStage> = {}): DemoStage => ({
  state,
  progress: '',
  error: '',
  elapsed_seconds: state === 'waiting' ? null : 3,
  estimate_seconds: 60,
  estimate_max_seconds: null,
  ...extra,
})

// A finished run: the Admin area's draft shape, Beginner written, Expert failed.
function finishedRun(): DemoRun {
  const draft = processedDraft()
  return {
    stages: { processing: stage('done'), beginner: stage('done'), expert: stage('failed', { error: 'No credits.' }) },
    recipe: { ...draft.recipe, id: 0, slug: '', slug_editable: false },
    working_copy: draft.working_copy,
    lists: draft.lists,
    revisions: {
      beginner: {
        method: [{ number: 1, text: 'Break the {r1} up, then bake for {r6}.', substeps: ['Use a fork.'] }],
        new_references: ['r6'],
        references: {
          r6: { kind: 'duration', label: '2–3 minutes' },
        },
        sources: [{ url: 'https://example.com/a', title: 'Melting chocolate' }],
        checks: [],
        stale: false,
      },
    },
  }
}

// The same run with no Must fix left, so it can be rewritten.
function fixedRun(): DemoRun {
  const run = finishedRun()
  run.working_copy!.issues.must_fix = []
  return run
}

const finished = finishedRun()

let config: DemoConfig
let runs: DemoRun[]
let startAnswer: { status: number; body: unknown }
let editAnswer: { status: number; body: unknown }
let rewriteAnswer: { status: number; body: unknown }
const fetchMock = vi.fn()

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}

beforeEach(() => {
  vi.clearAllMocks()
  widget = undefined
  widgets = []
  window.turnstile = turnstile
  config = { available: true, siteKey: 'site-key', used: 1, limit: 5, chat: false }
  runs = [finished]
  startAnswer = { status: 201, body: { id: 'run-1', used: 2, limit: 5 } }
  editAnswer = { status: 200, body: finished }
  rewriteAnswer = { status: 202, body: { ...fixedRun(), used: 3, limit: 5 } }
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url === '/recipes/api/demo') return json(config)
    if (url === '/recipes/api/demo/runs' && init?.method === 'POST') return json(startAnswer.body, startAnswer.status)
    if (url === '/recipes/api/demo/runs/run-1/edits') return json(editAnswer.body, editAnswer.status)
    if (url === '/recipes/api/demo/runs/run-1/rewrite') return json(rewriteAnswer.body, rewriteAnswer.status)
    if (url === '/recipes/api/demo/runs/run-1') return json(runs.length > 1 ? runs.shift() : runs[0])
    return json({ detail: 'Not Found' }, 404)
  })
  vi.stubGlobal('fetch', fetchMock)
  Element.prototype.scrollIntoView = vi.fn()
})

afterEach(() => {
  delete window.turnstile
  vi.unstubAllGlobals()
})

function renderDemo() {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/demo'] })
  renderWithQuery(<RouterProvider router={router} />)
}

async function paste(text = 'Brownies\n200 g chocolate\nMelt it.') {
  fireEvent.change(await screen.findByLabelText('Your recipe'), { target: { value: text } })
}

async function startRun() {
  renderDemo()
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))
  await screen.findByRole('region', { name: 'Your recipe in the editor' })
}

const region = (name: string) => within(screen.getByRole('region', { name }))
const posted = (url: string) =>
  fetchMock.mock.calls.filter(([u]) => u === url).map(([, init]) => JSON.parse((init as RequestInit).body as string))

test('a run needs a pasted recipe and a token, sends both, and shows the result', async () => {
  renderDemo()
  expect(await screen.findByTestId('demo-used')).toHaveTextContent('Demo runs used today: 1 of 5')
  const run = screen.getByRole('button', { name: 'Run the demo' })
  expect(run).toBeDisabled()

  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  expect(widget!.sitekey).toBe('site-key')
  expect(run).toBeDisabled()
  await act(() => widget!.callback('token-1'))
  expect(run).toBeEnabled()
  fireEvent.click(run)

  const editor = within(await screen.findByRole('region', { name: 'Your recipe in the editor' }))
  expect(editor.getByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  const [, init] = fetchMock.mock.calls.find(([url]) => url === '/recipes/api/demo/runs')!
  expect(JSON.parse(init.body as string)).toEqual({
    text: 'Brownies\n200 g chocolate\nMelt it.',
    captchaToken: 'token-1',
  })
  expect(screen.getByTestId('demo-used')).toHaveTextContent('Demo runs used today: 2 of 5')
  // Each token is used once.
  expect(turnstile.reset).toHaveBeenCalledWith('widget-1')
  // The Author's editor: its Issues panel and sections, with no slug.
  expect(editor.getByText('Missing yield')).toBeInTheDocument()
  expect(editor.getByText('Tapioca flour')).toBeInTheDocument()
  expect(editor.queryByText('Slug')).not.toBeInTheDocument()
  // The levels, References as words, the new one marked.
  const beginner = region('For a beginner')
  expect(beginner.getAllByRole('listitem')[0]).toHaveTextContent(/Break the tapioca flour up, then bake for ✦2–3 minutes\./)
  expect(beginner.getByRole('link', { name: 'Melting chocolate' })).toHaveAttribute('href', 'https://example.com/a')
  expect(region('For an expert').getByText('No credits.')).toBeInTheDocument()
})

test('the page says plainly it is a demo, that nothing is kept, and that publishing needs an account', async () => {
  renderDemo()

  expect(await screen.findByRole('heading', { name: 'Test-drive the recipe editor' })).toBeInTheDocument()
  // The note sits right above the recipe box, and the box points to it.
  const note = await screen.findByRole('note')
  expect(note).toHaveTextContent('This is a demo: nothing is saved, and it’s gone when you leave or after 30 minutes.')
  const box = screen.getByLabelText('Your recipe')
  expect(note.nextElementSibling).toBe(box)
  expect(box).toHaveAccessibleDescription(
    'This is a demo: nothing is saved, and it’s gone when you leave or after 30 minutes.',
  )
  expect(screen.getByRole('link', { name: 'Ask to join' })).toHaveAttribute('href', expect.stringMatching(/\/join$/))
  expect(screen.queryByRole('link', { name: /sign up/i })).not.toBeInTheDocument()
})

test('an edit goes to the demo run and the page shows the recipe it answers', async () => {
  await startRun()
  const edited = finishedRun()
  edited.working_copy!.title = 'Cheese Bread'
  edited.recipe!.title = 'Cheese Bread'
  editAnswer = { status: 200, body: edited }

  const basics = region('Basics')
  fireEvent.click(basics.getByRole('button', { name: 'Edit basics' }))
  fireEvent.change(basics.getByLabelText('Title'), { target: { value: 'Cheese Bread' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))

  expect(await screen.findByRole('heading', { name: 'Cheese Bread' })).toBeInTheDocument()
  const [edit] = posted('/recipes/api/demo/runs/run-1/edits')
  expect(edit).toMatchObject({ op: 'basics', title: 'Cheese Bread' })
  expect(edit).not.toHaveProperty('slug')
})

test('a refused edit shows the server’s words and keeps the form open', async () => {
  await startRun()
  editAnswer = { status: 422, body: { detail: 'The title can’t be empty.' } }

  const basics = region('Basics')
  fireEvent.click(basics.getByRole('button', { name: 'Edit basics' }))
  fireEvent.change(basics.getByLabelText('Title'), { target: { value: ' ' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))

  expect(await basics.findByRole('alert')).toHaveTextContent('The title can’t be empty.')
  expect(basics.getByLabelText('Title')).toBeInTheDocument()
})

test('a rewrite waits for every Must fix', async () => {
  await startRun()

  const levels = region('Rewritten steps')
  expect(levels.getByText('Fix the items marked “Must fix” first.')).toBeInTheDocument()
  expect(levels.getByRole('button', { name: 'Rewrite with my edits' })).toBeDisabled()
})

test('a rewrite takes its own token, counts a run and checks the run again', async () => {
  runs = [fixedRun()]
  await startRun()
  await waitFor(() => expect(widgets).toHaveLength(2))
  const levels = region('Rewritten steps')
  const button = levels.getByRole('button', { name: 'Rewrite with my edits' })
  expect(button).toBeDisabled()
  await act(() => widgets[1].callback('token-2'))
  const writing = fixedRun()
  writing.stages.beginner = stage('running')
  writing.stages.expert = stage('waiting')
  rewriteAnswer = { status: 202, body: { ...writing, used: 3, limit: 5 } }
  // The first check after the rewrite still finds it writing, the next finds it done.
  runs = [writing, fixedRun()]

  fireEvent.click(button)

  expect(await levels.findByText('Both Revisions are being written…')).toBeInTheDocument()
  expect(levels.queryByRole('region', { name: 'For a beginner' })).not.toBeInTheDocument()
  expect(screen.getByRole('region', { name: 'Your recipe in the editor' })).toBeInTheDocument()
  expect(posted('/recipes/api/demo/runs/run-1/rewrite')).toEqual([{ captchaToken: 'token-2' }])
  expect(screen.getByTestId('demo-used')).toHaveTextContent('Demo runs used today: 3 of 5')
  expect(turnstile.reset).toHaveBeenCalledWith('widget-2')
  await waitFor(() => expect(levels.queryByText('Both Revisions are being written…')).not.toBeInTheDocument(), {
    timeout: 4000,
  })
  expect(region('For a beginner').getAllByRole('listitem')[0]).toHaveTextContent('Break the tapioca flour up')
})

test('a run that is over says so', async () => {
  runs = []
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url === '/recipes/api/demo') return json(config)
    if (url === '/recipes/api/demo/runs' && init?.method === 'POST') return json(startAnswer.body, startAnswer.status)
    return json({ detail: 'This demo run is over. Demo runs are kept for 30 minutes.' }, 404)
  })
  renderDemo()
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('Demo runs are kept for 30 minutes.')
})

test('a running run shows its progress and is checked again', async () => {
  runs = [
    {
      stages: { processing: stage('running', { progress: 'Reading the ingredients.' }), beginner: stage('waiting'), expert: stage('waiting') },
      recipe: null,
      working_copy: null,
      lists: null,
      revisions: null,
    },
    finished,
  ]
  renderDemo()
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))

  expect(await screen.findByText('Reading the ingredients.')).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Running…' })).toBeDisabled()
  expect(
    await screen.findByRole('region', { name: 'Your recipe in the editor' }, { timeout: 4000 }),
  ).toBeInTheDocument()
})

test('nothing but the stages shows until every stage has finished; a finished stage inverts', async () => {
  const levelsRunning = finishedRun()
  levelsRunning.stages.beginner = stage('running', { progress: 'Adding doneness cues.' })
  levelsRunning.stages.expert = stage('waiting')
  runs = [levelsRunning, finished]
  renderDemo()
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))

  expect(await screen.findByText('Adding doneness cues.')).toBeInTheDocument()
  expect(screen.getByTestId('stage-Reading the recipe')).toHaveClass('bg-ink', 'text-page')
  expect(screen.getByTestId('stage-Rewriting for a beginner')).not.toHaveClass('bg-ink')
  expect(screen.queryByRole('region', { name: 'Your recipe in the editor' })).not.toBeInTheDocument()
  expect(screen.queryByRole('region', { name: 'Rewritten steps' })).not.toBeInTheDocument()

  expect(
    await screen.findByRole('region', { name: 'Your recipe in the editor' }, { timeout: 4000 }),
  ).toBeInTheDocument()
  expect(screen.getByRole('region', { name: 'Rewritten steps' })).toBeInTheDocument()
  expect(screen.getByTestId('stage-Rewriting for an expert')).not.toHaveClass('bg-ink')
})

test('past the cap the server’s message shows and the count is full', async () => {
  startAnswer = {
    status: 429,
    body: { detail: 'You’ve used all 5 demo runs for today. The next one is free in about 3 hours.', used: 5, limit: 5 },
  }
  renderDemo()
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('The next one is free in about 3 hours.')
  expect(screen.getByTestId('demo-used')).toHaveTextContent('Demo runs used today: 5 of 5')
  expect(screen.getByRole('button', { name: 'Run the demo' })).toBeDisabled()
})

test('with every run used the page says so and loads no check', async () => {
  config = { ...config, used: 5 }
  renderDemo()

  expect(await screen.findByText(/All Demos Used\. Reach out to the admin to create an account/)).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'ask to join' })).toHaveAttribute('href', '/recipes/join')
  expect(turnstile.render).not.toHaveBeenCalled()
})

test('a demo that is off says so', async () => {
  config = { available: false, siteKey: null, used: 0, limit: 5, chat: false }
  renderDemo()

  expect(await screen.findByText('The demo isn’t available right now. Try again another day.')).toBeInTheDocument()
  expect(screen.queryByLabelText('Your recipe')).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Paste your own' })).not.toBeInTheDocument()
})

test('the intro links the Showcase Recipe at Beginner and points down to the recipe box', async () => {
  const answer = fetchMock.getMockImplementation()!
  fetchMock.mockImplementation((url: string, init?: RequestInit) =>
    url === '/recipes/api/recipes'
      ? json({
          recipes: [
            { slug: 'newest', title: 'Newest Cake' },
            { slug: 'pao-de-queijo', title: 'Pão de Queijo' },
          ],
          showcase: 'pao-de-queijo',
        })
      : answer(url, init),
  )
  renderDemo()

  const example = await screen.findByRole('link', { name: 'See a finished Recipe: Pão de Queijo' })
  expect(example).toHaveAttribute('href', '/recipes/pao-de-queijo?level=beginner')
  const intro = example.closest('section')!
  expect(within(intro).getByRole('heading', { name: 'Test-drive the recipe editor' })).toBeInTheDocument()
  const own = await within(intro).findByRole('link', { name: 'Paste your own' })
  expect(own).toHaveAttribute('href', '#your-recipe')
  expect(document.getElementById('your-recipe')).toContainElement(screen.getByLabelText('Your recipe'))
  expect(screen.getByText('Before: what you paste')).toBeInTheDocument()
})

test('with no Showcase Recipe the demo offers no finished recipe', async () => {
  const answer = fetchMock.getMockImplementation()!
  fetchMock.mockImplementation((url: string, init?: RequestInit) =>
    url === '/recipes/api/recipes' ? json({ recipes: [{ slug: 'theirs', title: 'Theirs' }], showcase: null }) : answer(url, init),
  )
  renderDemo()

  expect(await screen.findByText('Before: what you paste')).toBeInTheDocument()
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(screen.queryByRole('link', { name: /See a finished Recipe/ })).not.toBeInTheDocument()
})

test('with Recipe chat off the demo draws no chat', async () => {
  renderDemo()

  expect(await screen.findByText('Before: what you paste')).toBeInTheDocument()
  await screen.findByLabelText('Your recipe')
  expect(screen.queryByRole('region', { name: 'What chat does' })).not.toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Pause the chat drawing' })).not.toBeInTheDocument()
})

test('with Recipe chat on the demo draws it at work, under the before-and-after picture', async () => {
  config = { ...config, chat: true }
  renderDemo()

  const chat = await screen.findByRole('region', { name: 'What chat does' })
  expect(within(chat).getByRole('heading', { name: 'Missing something? Ask the recipe' })).toBeInTheDocument()
  expect(within(chat).getByRole('figure')).toHaveAccessibleName(/A Reader opens “Ask about the recipe”/)
  expect(within(chat).getByRole('button', { name: 'Pause the chat drawing' })).toBeInTheDocument()
  const picture = screen.getByRole('region', { name: 'What a demo makes' })
  expect(picture.compareDocumentPosition(chat) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
})

test('a demo that is off still draws chat while chat is on', async () => {
  config = { available: false, siteKey: null, used: 0, limit: 5, chat: true }
  renderDemo()

  expect(await screen.findByRole('region', { name: 'What chat does' })).toBeInTheDocument()
  expect(screen.getByText('The demo isn’t available right now. Try again another day.')).toBeInTheDocument()
})

test('a finished run is not checked again', async () => {
  await startRun()
  const checks = () => fetchMock.mock.calls.filter(([url]) => url === '/recipes/api/demo/runs/run-1').length
  const seen = checks()
  await new Promise((resolve) => setTimeout(resolve, 2500))
  expect(checks()).toBe(seen)
})

test('leaving the Demo and coming back keeps today’s count', async () => {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/demo'] })
  renderWithQuery(<RouterProvider router={router} />)
  await paste()
  await waitFor(() => expect(widget).toBeDefined())
  await act(() => widget!.callback('token-1'))
  fireEvent.click(screen.getByRole('button', { name: 'Run the demo' }))
  await screen.findByRole('region', { name: 'Your recipe in the editor' })
  // The server counts the run too, so asking again behind the page agrees.
  config = { ...config, used: 2 }

  await act(() => router.navigate('/join'))
  await screen.findByRole('heading', { name: 'Publish your own Recipes' })
  await act(() => router.navigate('/demo'))

  // At once, from what the page had: no Loading… in between.
  expect(await screen.findByTestId('demo-used')).toHaveTextContent('Demo runs used today: 2 of 5')
  expect(screen.queryByText('Loading…')).not.toBeInTheDocument()
})

test('a check that went out before an edit answered can’t undo the edit', async () => {
  // The editor is open while "Rewrite with my edits" writes the levels again.
  runs = [fixedRun()]
  await startRun()
  await waitFor(() => expect(widgets).toHaveLength(2))
  await act(() => widgets[1].callback('token-2'))
  const writing = fixedRun()
  writing.stages.beginner = stage('running')
  rewriteAnswer = { status: 202, body: { ...writing, used: 3, limit: 5 } }
  // The next check goes out and waits; meanwhile an edit is saved.
  let answerCheck: (run: DemoRun) => void = () => {}
  const answer = fetchMock.getMockImplementation()!
  fetchMock.mockImplementation((url: string, init?: RequestInit) =>
    url === '/recipes/api/demo/runs/run-1'
      ? new Promise<Response>((resolve) => {
          answerCheck = (run) => resolve(new Response(JSON.stringify(run), { headers: { 'Content-Type': 'application/json' } }))
        })
      : answer(url, init),
  )
  const checks = () => fetchMock.mock.calls.filter(([u]) => u === '/recipes/api/demo/runs/run-1').length
  const before = checks()
  fireEvent.click(region('Rewritten steps').getByRole('button', { name: 'Rewrite with my edits' }))
  await waitFor(() => expect(checks()).toBeGreaterThan(before), { timeout: 4000 })
  // The edit answers with the run as it is now: both levels written.
  const edited = fixedRun()
  edited.working_copy!.title = 'Cheese Bread'
  edited.recipe!.title = 'Cheese Bread'
  editAnswer = { status: 200, body: edited }

  const basics = region('Basics')
  fireEvent.click(basics.getByRole('button', { name: 'Edit basics' }))
  fireEvent.change(basics.getByLabelText('Title'), { target: { value: 'Cheese Bread' } })
  fireEvent.click(basics.getByRole('button', { name: 'Save basics' }))
  expect(await screen.findByRole('heading', { name: 'Cheese Bread' })).toBeInTheDocument()
  await waitFor(() => expect(region('Rewritten steps').queryByText('Both Revisions are being written…')).toBeNull())

  // The older check answers last, with the old title and a level still being written: it's dropped.
  await act(async () => answerCheck(writing))
  await new Promise((resolve) => setTimeout(resolve, 50))
  expect(screen.getByRole('heading', { name: 'Cheese Bread' })).toBeInTheDocument()
  expect(region('Rewritten steps').queryByText('Both Revisions are being written…')).toBeNull()
})
