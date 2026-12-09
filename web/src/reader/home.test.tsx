import { fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { RecipeCard } from './home'

// Newest first, as FastAPI sends them.
const CARDS: RecipeCard[] = [
  {
    slug: 'pao-de-queijo',
    title: 'Pão de Queijo',
    photo: null,
    makes: '30 pieces',
    time: 'About 4 hr (1 hr 15 min active)',
    category: 'Breads',
    byline: 'A Cook',
  },
  {
    slug: 'brownies',
    title: 'Fudgy Brownies',
    photo: '/photos/brownies-600.webp',
    makes: '16 brownies',
    time: 'About 1 hr',
    category: 'Bars & brownies',
    byline: 'Nishant Sinha',
  },
  {
    slug: 'focaccia',
    title: 'Rosemary Focaccia',
    photo: null,
    makes: '12 pieces',
    time: '',
    category: 'Breads',
    byline: 'A Cook',
  },
]

function renderHome(body: unknown, status = 200) {
  const fetch = vi.fn(() => Promise.resolve(Response.json(body, { status })))
  vi.stubGlobal('fetch', fetch)
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes'] })
  render(<RouterProvider router={router} />)
  return fetch
}

const titles = () =>
  within(screen.getByRole('list', { name: 'Recipes' }))
    .getAllByRole('heading')
    .map((h) => h.textContent)

afterEach(() => {
  vi.unstubAllGlobals()
})

test('the home page shows a card for each published Recipe, newest first', async () => {
  const fetch = renderHome({ recipes: CARDS })

  expect(await screen.findByRole('heading', { name: 'Pão de Queijo' })).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes', expect.anything())
  expect(titles()).toEqual(['Pão de Queijo', 'Fudgy Brownies', 'Rosemary Focaccia'])
  const card = screen.getByRole('link', { name: /Pão de Queijo/ })
  expect(card).toHaveAttribute('href', '/recipes/pao-de-queijo')
  expect(within(card).getByText('Breads')).toBeInTheDocument()
  expect(within(card).getByText('By A Cook')).toBeInTheDocument()
  expect(within(card).getByText('Makes 30 pieces')).toBeInTheDocument()
  expect(within(card).getByText('About 4 hr (1 hr 15 min active)')).toBeInTheDocument()
})

test('a card with a photo shows it; one without shows a coloured block with its title', async () => {
  renderHome({ recipes: CARDS })

  const withPhoto = await screen.findByRole('link', { name: /Fudgy Brownies/ })
  expect(within(withPhoto).getByRole('presentation')).toHaveAttribute('src', '/photos/brownies-600.webp')
  const without = screen.getByRole('link', { name: /Pão de Queijo/ })
  expect(within(without).queryByRole('presentation')).toBeNull()
  expect(within(without).getAllByText('Pão de Queijo')).toHaveLength(2)
})

test('A to Z sorts by title, ignoring accents, and Newest goes back', async () => {
  renderHome({ recipes: CARDS })
  await screen.findByRole('heading', { name: 'Pão de Queijo' })

  const sort = screen.getByRole('combobox', { name: 'Sort by' })
  fireEvent.change(sort, { target: { value: 'az' } })
  expect(titles()).toEqual(['Fudgy Brownies', 'Pão de Queijo', 'Rosemary Focaccia'])
  expect(sort).toHaveValue('az')

  fireEvent.change(sort, { target: { value: 'newest' } })
  expect(titles()).toEqual(['Pão de Queijo', 'Fudgy Brownies', 'Rosemary Focaccia'])
})

test('Category chips filter the grid; only Categories with a Recipe get one', async () => {
  renderHome({ recipes: CARDS })
  await screen.findByRole('heading', { name: 'Pão de Queijo' })

  const chips = within(screen.getByRole('group', { name: 'Categories' })).getAllByRole('button')
  expect(chips.map((c) => c.textContent)).toEqual(['All', 'Bars & brownies', 'Breads'])

  fireEvent.click(screen.getByRole('button', { name: /^Breads/ }))
  expect(titles()).toEqual(['Pão de Queijo', 'Rosemary Focaccia'])
  expect(screen.getByRole('button', { name: /^Breads/ })).toHaveAttribute('aria-pressed', 'true')

  fireEvent.click(screen.getByRole('button', { name: /^All/ }))
  expect(titles()).toHaveLength(3)
})

test('search narrows the grid by title or Category, ignoring case and accents', async () => {
  renderHome({ recipes: CARDS })
  await screen.findByRole('heading', { name: 'Pão de Queijo' })

  const search = screen.getByRole('searchbox', { name: 'Search recipes' })
  fireEvent.change(search, { target: { value: 'QUEIJO' } })
  expect(titles()).toEqual(['Pão de Queijo'])

  fireEvent.change(search, { target: { value: 'bread' } })
  expect(titles()).toEqual(['Pão de Queijo', 'Rosemary Focaccia'])

  fireEvent.change(search, { target: { value: 'lasagne' } })
  expect(screen.queryByRole('list', { name: 'Recipes' })).toBeNull()
  expect(screen.getByText('No recipes match “lasagne”.')).toBeInTheDocument()

  fireEvent.change(search, { target: { value: '' } })
  expect(titles()).toHaveLength(3)
})

test('search and a Category chip combine', async () => {
  renderHome({ recipes: CARDS })
  await screen.findByRole('heading', { name: 'Pão de Queijo' })

  fireEvent.click(screen.getByRole('button', { name: /^Breads/ }))
  fireEvent.change(screen.getByRole('searchbox', { name: 'Search recipes' }), { target: { value: 'rose' } })
  expect(titles()).toEqual(['Rosemary Focaccia'])
})

test('with nothing published, the page says so', async () => {
  renderHome({ recipes: [] })

  expect(await screen.findByText('No recipes yet')).toBeInTheDocument()
  expect(screen.queryByRole('group', { name: 'Categories' })).toBeNull()
})

test('when the list can’t be loaded, the page says so', async () => {
  renderHome({ detail: 'down' }, 503)

  expect(await screen.findByRole('alert')).toHaveTextContent('Recipes couldn’t be loaded')
})

test('past the rate limit the home page shows the server’s message and that it’s temporary', async () => {
  renderHome({ detail: 'Too many requests. Wait a minute and try again.' }, 429)

  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent('Too many requests. Wait a minute and try again. The limit is temporary.')
  expect(alert).not.toHaveTextContent('429')
})

test('a 429 without the server’s message still says to wait', async () => {
  vi.stubGlobal('fetch', vi.fn(() => Promise.resolve(new Response('Too Many Requests', { status: 429 }))))
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes'] })
  render(<RouterProvider router={router} />)

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Too many requests. Wait a minute and try again. The limit is temporary.',
  )
})
