import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { OFFERED_KEY, setTourPlace } from './tourState'
import { BROWNIES } from '../reader/testRecipe'

// The first-visit tour: offered once ever, then a card that walks the demo and a finished Recipe.

beforeEach(() => {
  localStorage.removeItem(OFFERED_KEY)
  sessionStorage.clear()
  Element.prototype.scrollIntoView = vi.fn()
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
  render(<RouterProvider router={router} />)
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

test('the tour walks the demo, then the oldest Recipe at each Level, ringing what it explains', async () => {
  const router = renderAt('/recipes/')
  fireEvent.click(await screen.findByRole('button', { name: 'Take the tour' }, { timeout: 5000 }))

  const card = () => screen.getByRole('complementary', { name: 'Tour' })
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/demo'), { timeout: 5000 })
  expect(card()).toHaveTextContent('Start with the test drive')
  await waitFor(() => expect(document.querySelector('[data-tour="demo-summary"]')).toHaveClass('tour-target'), { timeout: 5000 })

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  expect(card()).toHaveTextContent('What comes out')

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/brownies'), { timeout: 5000 })
  expect(router.state.location.search).toBe('?level=hobbyist')
  expect(card()).toHaveTextContent('Choose how much help you want')
  const levels = await screen.findByRole('radiogroup', { name: 'Expertise level' }, { timeout: 5000 })
  await waitFor(() => expect(levels).toHaveClass('tour-target'), { timeout: 5000 })

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.search).toBe('?level=beginner'), { timeout: 5000 })
  await waitFor(
    () =>
      expect(within(levels).getByRole('radio', { name: 'Beginner' })).toHaveAttribute('aria-checked', 'true'),
    { timeout: 5000 },
  )

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  expect(card()).toHaveTextContent('Ingredients sit with their steps')
  await waitFor(() => expect(screen.getAllByRole('list', { name: 'You’ll need' })[0]).toHaveClass('tour-target'), { timeout: 5000 })

  fireEvent.click(within(card()).getByRole('button', { name: 'Next' }))
  await waitFor(() => expect(router.state.location.search).toBe('?level=expert'), { timeout: 5000 })
  fireEvent.click(within(card()).getByRole('button', { name: 'Done' }))
  expect(screen.queryByRole('complementary', { name: 'Tour' })).toBeNull()
})

test('a first visit that lands on a recipe sees no offer and keeps it for later', async () => {
  localStorage.removeItem(OFFERED_KEY)
  renderAt('/recipes/brownies')
  expect(await screen.findByRole('heading', { level: 1 })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Take the tour' })).not.toBeInTheDocument()
  expect(localStorage.getItem(OFFERED_KEY)).toBeNull()
})
