import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { TurnstileApi } from '../admin/Turnstile'
import type { DemoConfig, DemoRun, DemoStage } from './demo'

// /recipes/demo: the demo's settings, a Turnstile token per run, the x of 5 count, and a run
// shown as it goes. `fetch` and `window.turnstile` are fakes.

type Options = Parameters<TurnstileApi['render']>[1]
let widget: Options | undefined
const turnstile = {
  render: vi.fn((_container: HTMLElement, options: Options) => {
    widget = options
    return 'widget-1'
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
  ...extra,
})

const finished: DemoRun = {
  stages: { processing: stage('done'), beginner: stage('done'), expert: stage('failed', { error: 'No credits.' }) },
  recipe: {
    title: 'Fudgy brownies',
    headnote: '',
    yield: '16 brownies',
    category: 'Bars',
    equipment: ['8 by 8 inch square pan'],
    groups: [{ name: '', lines: ['200 g dark chocolate, chopped'] }],
    method: [{ number: 1, text: 'Melt the 200 g dark chocolate.', substeps: [] }],
    issues: { must_fix: ['Step 2 names an ingredient that isn’t listed.'], check: [], fyi: [] },
  },
  levels: {
    beginner: {
      method: [{ number: 1, text: 'Break the chocolate into small pieces.', substeps: ['Use a knife.'] }],
      sources: [{ url: 'https://example.com/a', title: 'Melting chocolate' }],
    },
  },
}

let config: DemoConfig
let runs: DemoRun[]
let startAnswer: { status: number; body: unknown }
const fetchMock = vi.fn()

function json(body: unknown, status = 200) {
  return Promise.resolve(new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } }))
}

beforeEach(() => {
  vi.clearAllMocks()
  widget = undefined
  window.turnstile = turnstile
  config = { available: true, siteKey: 'site-key', used: 1, limit: 5 }
  runs = [finished]
  startAnswer = { status: 201, body: { id: 'run-1', used: 2, limit: 5 } }
  fetchMock.mockImplementation((url: string, init?: RequestInit) => {
    if (url === '/recipes/api/demo') return json(config)
    if (url === '/recipes/api/demo/runs' && init?.method === 'POST') return json(startAnswer.body, startAnswer.status)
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
  render(<RouterProvider router={router} />)
}

async function paste(text = 'Brownies\n200 g chocolate\nMelt it.') {
  fireEvent.change(await screen.findByLabelText('Your recipe'), { target: { value: text } })
}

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

  expect(await screen.findByText('Fudgy brownies')).toBeInTheDocument()
  const [, init] = fetchMock.mock.calls.find(([url]) => url === '/recipes/api/demo/runs')!
  expect(JSON.parse(init.body as string)).toEqual({
    text: 'Brownies\n200 g chocolate\nMelt it.',
    captchaToken: 'token-1',
  })
  expect(screen.getByTestId('demo-used')).toHaveTextContent('Demo runs used today: 2 of 5')
  // Each token is used once.
  expect(turnstile.reset).toHaveBeenCalledWith('widget-1')
  expect(screen.getByText('Step 2 names an ingredient that isn’t listed.')).toBeInTheDocument()
  expect(screen.getByText('200 g dark chocolate, chopped')).toBeInTheDocument()
  expect(screen.getByText('Break the chocolate into small pieces.')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Melting chocolate' })).toHaveAttribute('href', 'https://example.com/a')
  expect(screen.getAllByText('No credits.').length).toBeGreaterThan(0)
})

test('a running run shows its progress and is checked again', async () => {
  runs = [
    {
      stages: { processing: stage('running', { progress: 'Reading the ingredients.' }), beginner: stage('waiting'), expert: stage('waiting') },
      recipe: null,
      levels: {},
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
  expect(await screen.findByText('Fudgy brownies', {}, { timeout: 4000 })).toBeInTheDocument()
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

  expect(await screen.findByText('You’ve used today’s demo runs. Come back tomorrow for more.')).toBeInTheDocument()
  expect(turnstile.render).not.toHaveBeenCalled()
})

test('a demo that is off says so', async () => {
  config = { available: false, siteKey: null, used: 0, limit: 5 }
  renderDemo()

  expect(await screen.findByText('The demo isn’t available right now. Try again another day.')).toBeInTheDocument()
  expect(screen.queryByLabelText('Your recipe')).not.toBeInTheDocument()
})
