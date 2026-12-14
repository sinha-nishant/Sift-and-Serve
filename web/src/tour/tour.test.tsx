import { act, cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { OFFERED_KEY, setTourPlace } from './tourState'
import { BROWNIES } from '../reader/testRecipe'

// The first-visit tour: offered once ever, then a card that walks the demo and a finished Recipe.
// jsdom can't lay out, so these check what the Reader reads and where the tour takes them, not where
// Joyride places its card.

beforeEach(() => {
  localStorage.removeItem(OFFERED_KEY)
  sessionStorage.clear()
  vi.stubGlobal(
    'fetch',
    vi.fn((url: string) => {
      const json = (body: unknown) => Promise.resolve(Response.json(body))
      if (url === '/recipes/api/recipes') return json({ recipes: [{ slug: 'newest', title: 'New' }, { slug: 'brownies', title: 'Fudgy Brownies' }], showcase: 'brownies' })
      if (url === '/recipes/api/demo') return json({ available: false, used: 0, limit: 5 })
      const level = new URL(url, 'http://x').searchParams.get('level') ?? 'hobbyist'
      if (url.startsWith('/recipes/api/recipes/brownies')) return json({ ...BROWNIES, level, levels: ['beginner', 'hobbyist', 'expert'] })
      return Promise.resolve(new Response('{}', { status: 404 }))
    }),
  )
})

afterEach(() => {
  act(() => setTourPlace(null))
  vi.unstubAllGlobals()
})

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  renderWithQuery(<RouterProvider router={router} />)
  return router
}

test('the tour is offered on the first visit only', async () => {
  renderAt('/recipes/')
  const offer = await screen.findByRole('complementary', { name: 'Tour' }, { timeout: 5000 })
  expect(offer).toHaveTextContent('New here?')
  fireEvent.click(within(offer).getByRole('button', { name: 'No thanks' }))
  expect(screen.queryByRole('complementary', { name: 'Tour' })).toBeNull()
  cleanup()

  renderAt('/recipes/demo')
  await screen.findByRole('heading', { name: 'Test-drive the recipe editor' }, { timeout: 5000 })
  expect(screen.queryByText('New here?')).toBeNull()
})

// While it runs, the tour's card is Joyride's dialog, beside what the step explains.
const card = () => screen.getByRole('alertdialog', { name: 'Tour' })
const cardSays = (text: string) => waitFor(() => expect(card()).toHaveTextContent(text), { timeout: 5000 })

test('the tour walks the demo, then the oldest Recipe at each Level, across pages', async () => {
  const router = renderAt('/recipes/')
  fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }, { timeout: 5000 }))

  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/demo'), { timeout: 5000 })
  await cardSays('Start with the test drive')
  expect(within(card()).queryByRole('button', { name: 'Back' })).toBeNull()

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await cardSays('What comes out')

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/brownies'), { timeout: 5000 })
  expect(router.state.location.search).toBe('?level=hobbyist')
  await cardSays('Choose how much help you want')

  fireEvent.click(within(card()).getByRole('button', { name: 'Back' }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/demo'), { timeout: 5000 })
  await cardSays('What comes out')
  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await cardSays('Choose how much help you want')

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.search).toBe('?level=beginner'), { timeout: 5000 })
  await cardSays('Beginner talks you through it')
  const levels = screen.getByRole('radiogroup', { name: 'Expertise level' })
  await waitFor(
    () => expect(within(levels).getByRole('radio', { name: 'Beginner' })).toHaveAttribute('aria-checked', 'true'),
    { timeout: 5000 },
  )

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await cardSays('Ingredients sit with their steps')

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.search).toBe('?level=expert'), { timeout: 5000 })
  await cardSays('Expert keeps it short')
  fireEvent.click(within(card()).getByRole('button', { name: 'Done' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog', { name: 'Tour' })).toBeNull())
})

test('ending the tour closes it, and it stays closed on the next page', async () => {
  const router = renderAt('/recipes/')
  fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }, { timeout: 5000 }))
  await cardSays('Start with the test drive')

  fireEvent.click(within(card()).getByRole('button', { name: 'End tour' }))
  await waitFor(() => expect(screen.queryByRole('alertdialog', { name: 'Tour' })).toBeNull())
  await act(() => router.navigate('/brownies'))
  expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
  expect(screen.queryByRole('alertdialog', { name: 'Tour' })).toBeNull()
  expect(screen.queryByRole('complementary', { name: 'Tour' })).toBeNull()
})

test('a Reader who wanders off mid-tour can pick it up again', async () => {
  const router = renderAt('/recipes/')
  fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }, { timeout: 5000 }))
  await cardSays('Start with the test drive')

  await act(() => router.navigate('/'))
  const paused = await screen.findByRole('complementary', { name: 'Tour' })
  expect(screen.queryByRole('alertdialog', { name: 'Tour' })).toBeNull()
  fireEvent.click(within(paused).getByRole('button', { name: 'Continue the tour' }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/demo'), { timeout: 5000 })
  await cardSays('Start with the test drive')
})

test('a first visit that lands on a recipe sees no offer and keeps it for later', async () => {
  localStorage.removeItem(OFFERED_KEY)
  renderAt('/recipes/brownies')
  expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Take the tour' })).not.toBeInTheDocument()
  expect(localStorage.getItem(OFFERED_KEY)).toBeNull()
})

test('the home page, the Demo and the tour share one request for the cards', async () => {
  const router = renderAt('/recipes/')
  await screen.findByRole('link', { name: /Fudgy Brownies/ }, { timeout: 5000 })
  fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }, { timeout: 5000 }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/demo'), { timeout: 5000 })
  await cardSays('Start with the test drive')

  const asked = vi.mocked(fetch).mock.calls.filter(([url]) => url === '/recipes/api/recipes')
  expect(asked).toHaveLength(1)
})
