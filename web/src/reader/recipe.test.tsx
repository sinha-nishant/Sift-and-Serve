import { render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { ReaderRecipe } from './recipe'

const BROWNIES: ReaderRecipe = {
  slug: 'brownies',
  title: 'Fudgy Brownies',
  headnote: 'Dense and dark.',
  photo: null,
  makes: '16 brownies',
  pan: '8×8 square pan',
  equipment: ['8×8 square pan', 'parchment paper'],
  groups: [
    {
      name: 'Ganache',
      lines: [
        {
          amount: '134 g',
          item: 'Dark chocolate',
          brand: 'Guittard',
          prep_note: 'chopped',
          substitution_note: '',
          optional: false,
          looked_up: false,
        },
        {
          amount: '½ cup (100 g)',
          item: 'Coconut oil',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: true,
        },
      ],
    },
    {
      name: '',
      lines: [
        {
          amount: '',
          item: 'Salt, to taste',
          brand: '',
          prep_note: '',
          substitution_note: '',
          optional: false,
          looked_up: false,
        },
      ],
    },
  ],
  sources: [{ item: 'coconut oil', sources: [{ name: 'USDA FoodData Central', url: 'https://fdc.nal.usda.gov/' }] }],
  opening_note: '',
  method: [
    {
      number: 1,
      of: 2,
      parts: [{ text: 'Melt the ' }, { text: 'chocolate', kind: 'ingredient' }, { text: '.' }],
      substeps: [{ number: '1.1', parts: [{ text: 'Stir in the oil.' }] }],
      needs: [
        { amount: '134 g', item: 'dark chocolate' },
        { amount: '½ cup (100 g)', item: 'coconut oil' },
      ],
    },
    {
      number: 2,
      of: 2,
      parts: [
        { text: 'Bake at ' },
        { text: '350°F (180°C)', kind: 'temperature' },
        { text: ' for ' },
        { text: '25 minutes', kind: 'duration' },
        { text: '.' },
      ],
      substeps: [],
      needs: [],
    },
  ],
}

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  render(<RouterProvider router={router} />)
}

function stubFetch(response: Response) {
  const fetch = vi.fn(() => Promise.resolve(response))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('a Reader opens a published recipe at /recipes/<slug>', async () => {
  const fetch = stubFetch(Response.json(BROWNIES))

  renderAt('/recipes/brownies')

  expect(await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies', expect.anything())
  expect(screen.getByText('Dense and dark.')).toBeInTheDocument()
  expect(screen.getByText('16 brownies')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Jump to method' })).toHaveAttribute('href', '#method')
  expect(screen.getByRole('img', { name: 'Recipe photo' })).toBeInTheDocument()

  const equipment = screen.getByRole('list', { name: 'Equipment' })
  expect(within(equipment).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    '8×8 square pan',
    'parchment paper',
  ])
})

test('ingredients are grouped, and a looked-up value links to its Source', async () => {
  stubFetch(Response.json(BROWNIES))

  renderAt('/recipes/brownies')

  const ingredients = await screen.findByRole('region', { name: 'Ingredients' })
  expect(within(ingredients).getByRole('heading', { name: 'Ganache' })).toBeInTheDocument()
  expect(within(ingredients).getByText('134 g')).toBeInTheDocument()
  expect(within(ingredients).getByText('Salt, to taste')).toBeInTheDocument()
  // Only the looked-up line gets a marker, and it points at Sources.
  const markers = within(ingredients).getAllByRole('link', { name: 'Looked up: see Sources' })
  expect(markers).toHaveLength(1)
  expect(markers[0]).toHaveAttribute('href', '#sources')

  const sources = screen.getByRole('region', { name: 'Sources' })
  expect(within(sources).getByText(/coconut oil/)).toBeInTheDocument()
  expect(within(sources).getByRole('link', { name: 'USDA FoodData Central' })).toHaveAttribute(
    'href',
    'https://fdc.nal.usda.gov/',
  )
})

test('the method shows numbered step cards with sub-steps and what each step needs', async () => {
  stubFetch(Response.json(BROWNIES))

  renderAt('/recipes/brownies')

  const method = await screen.findByRole('region', { name: 'Method' })
  expect(method).toHaveAttribute('id', 'method')
  const [first, second] = within(method).getAllByRole('article')
  expect(within(first).getByText('1 of 2')).toBeInTheDocument()
  expect(within(first).getByText('1.1')).toBeInTheDocument()
  const needs = within(first).getByRole('list', { name: 'You’ll need' })
  expect(within(needs).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    '134 g dark chocolate',
    '½ cup (100 g) coconut oil',
  ])
  expect(within(second).getByText('2 of 2')).toBeInTheDocument()
  expect(second).toHaveTextContent('Bake at 350°F (180°C) for 25 minutes.')
  expect(within(second).getByText('350°F (180°C)').tagName).toBe('STRONG')
  expect(within(second).queryByRole('list', { name: 'You’ll need' })).toBeNull()
})

test('a draft or unknown slug shows a not-found page linking to /recipes', async () => {
  stubFetch(Response.json({ detail: 'No such recipe.' }, { status: 404 }))

  renderAt('/recipes/not-published-yet')

  expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'All recipes' })).toHaveAttribute('href', '/recipes')
})

test('the page says so when the recipe cannot be loaded', async () => {
  stubFetch(new Response('Bad Gateway', { status: 502 }))

  renderAt('/recipes/brownies')

  expect(await screen.findByRole('alert')).toHaveTextContent('This recipe couldn’t be loaded')
})
