import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { ReaderRecipe } from './recipe'

const BROWNIES: ReaderRecipe = {
  slug: 'brownies',
  level: 'hobbyist',
  factor: 1,
  grams: true,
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
  scales: [
    { factor: 0.5, label: '½×', available: false, reason: 'No standard pan fits half this recipe' },
    { factor: 1, label: '1×', available: true, reason: '' },
    { factor: 2, label: '2×', available: true, reason: '' },
  ],
  levels: ['beginner', 'hobbyist', 'expert'],
  untested_warning: '',
  thermometer_warning: false,
  method_sources: [],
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
  // The title the server gives the page (spec §11), kept when the web app opens it.
  // Set in an effect, which can run just after the heading appears.
  await waitFor(() => expect(document.title).toBe('Fudgy Brownies · Recipes · Nishant Sinha'))
  expect(screen.getByRole('link', { name: 'Jump to method' })).toHaveAttribute('href', '#method')
  // No photo: the page starts at its title.
  expect(screen.queryByRole('img')).not.toBeInTheDocument()

  const equipment = screen.getByRole('list', { name: 'Equipment' })
  expect(within(equipment).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    '8×8 square pan',
    'parchment paper',
  ])
})

test('the recipe page shows the 1600 px photo, whole, from Supabase', async () => {
  const photo = {
    large: 'https://ref.supabase.co/storage/v1/object/public/photos/a-1600.webp',
    small: 'https://ref.supabase.co/storage/v1/object/public/photos/a-600.webp',
  }
  stubFetch(Response.json({ ...BROWNIES, photo }))

  renderAt('/recipes/brownies')

  const img = await screen.findByRole('img', { name: 'Fudgy Brownies' })
  expect(img).toHaveAttribute('src', photo.large)
  expect(img).toHaveClass('object-contain')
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

test('past the rate limit the page shows the server’s message and that it’s temporary', async () => {
  stubFetch(
    Response.json({ detail: 'Too many requests. Wait a minute and try again.' }, { status: 429, headers: { 'Retry-After': '30' } }),
  )

  renderAt('/recipes/brownies')

  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent('Too many requests. Wait a minute and try again.')
  expect(alert).toHaveTextContent('The limit is temporary.')
  expect(alert).not.toHaveTextContent('429')
})

// ---------- Reader choices (#51) ----------

// The server's page for each choice, by query string: every number comes from there.
function serve(pages: Record<string, Partial<ReaderRecipe>>) {
  const fetch = vi.fn((url: string) => {
    const query = url.split('?')[1] ?? ''
    const page = pages[query]
    return Promise.resolve(
      page ? Response.json({ ...BROWNIES, ...page }) : Response.json({ detail: 'No such recipe.' }, { status: 404 }),
    )
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('a shared link opens Hobbyist at 1× with grams, and there is no Print button', async () => {
  const fetch = serve({ '': {} })

  renderAt('/recipes/brownies')

  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  expect(within(level).getByRole('radio', { name: 'Hobbyist' })).toHaveAttribute('aria-checked', 'true')
  const scale = screen.getByRole('radiogroup', { name: 'Batch size' })
  expect(within(scale).getByRole('radio', { name: '1×' })).toHaveAttribute('aria-checked', 'true')
  expect(screen.getByRole('checkbox', { name: 'Show grams' })).toBeChecked()
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies', expect.anything())
  expect(screen.queryByText(/AI-written/)).toBeNull()
  expect(screen.queryByRole('button', { name: /print/i })).toBeNull()
})

test('Beginner shows its Method with the disclaimer, the thermometer warning and its Sources', async () => {
  const fetch = serve({
    '': {},
    'level=beginner': {
      level: 'beginner',
      thermometer_warning: true,
      method_sources: [{ url: 'https://example.com/mistakes', title: 'Brownie mistakes' }],
      method: [{ ...BROWNIES.method[0], parts: [{ text: 'Melt the chocolate slowly.' }] }],
    },
    'level=expert': { level: 'expert', headnote: '' },
  })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })

  fireEvent.click(within(level).getByRole('radio', { name: 'Beginner' }))

  expect(await screen.findByText('Melt the chocolate slowly.')).toBeInTheDocument()
  expect(fetch).toHaveBeenLastCalledWith('/recipes/api/recipes/brownies?level=beginner', expect.anything())
  expect(within(level).getByRole('radio', { name: 'Beginner' })).toHaveAttribute('aria-checked', 'true')
  expect(
    screen.getByText('AI-written from the Hobbyist version. Amounts, times and temperatures are unchanged.'),
  ).toBeInTheDocument()
  expect(screen.getByRole('note')).toHaveTextContent('This recipe needs a food thermometer.')
  const method = screen.getByRole('region', { name: 'Method' })
  expect(within(method).getByRole('link', { name: 'Brownie mistakes' })).toHaveAttribute(
    'href',
    'https://example.com/mistakes',
  )

  // Expert: the disclaimer stays, the Headnote goes, and the warning and Sources are Beginner's.
  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))
  await waitFor(() => expect(screen.queryByText('Dense and dark.')).toBeNull())
  expect(screen.getByText(/AI-written from the Hobbyist version/)).toBeInTheDocument()
  expect(screen.queryByRole('note')).toBeNull()
  expect(within(method).queryByRole('link', { name: 'Brownie mistakes' })).toBeNull()

  // Back to Beginner: already loaded, so no new request.
  const calls = fetch.mock.calls.length
  fireEvent.click(within(level).getByRole('radio', { name: 'Beginner' }))
  expect(await screen.findByText('Melt the chocolate slowly.')).toBeInTheDocument()
  expect(fetch.mock.calls.length).toBe(calls)
})

test('2× shows the stored scaled page with the untested-scale warning above the list', async () => {
  const fetch = serve({
    '': {},
    'scale=2': {
      factor: 2,
      makes: '32 brownies',
      pan: '9×13 rectangular pan',
      untested_warning:
        'Not tested at double size. This version uses a 9×13 rectangular pan instead of the original. Watch the bake and check doneness early.',
    },
  })
  renderAt('/recipes/brownies')
  const scale = await screen.findByRole('radiogroup', { name: 'Batch size' })

  fireEvent.click(within(scale).getByRole('radio', { name: '2×' }))

  expect(await screen.findByText('32 brownies')).toBeInTheDocument()
  expect(fetch).toHaveBeenLastCalledWith('/recipes/api/recipes/brownies?scale=2', expect.anything())
  const warning = screen.getByRole('status')
  expect(warning).toHaveTextContent('Not tested at double size.')
  expect(within(warning).getByText('Not tested at double size.').tagName).toBe('B')
})

test('an unavailable scale is disabled, with its reason on hover or tap', async () => {
  const fetch = serve({ '': {} })
  renderAt('/recipes/brownies')
  const scale = await screen.findByRole('radiogroup', { name: 'Batch size' })
  const half = within(scale).getByRole('radio', { name: '½×, unavailable' })
  expect(half).toHaveAttribute('aria-disabled', 'true')
  expect(half).toHaveAttribute('title', 'No standard pan fits half this recipe')

  fireEvent.click(half)

  expect(screen.getByRole('status')).toHaveTextContent('No standard pan fits half this recipe')
  expect(half).toHaveAccessibleDescription('No standard pan fits half this recipe')
  expect(half).toHaveAttribute('aria-checked', 'false')
  expect(fetch).toHaveBeenCalledTimes(1)
})

test('Show grams off asks for the page without grams', async () => {
  const fetch = serve({
    '': {},
    'grams=false': { grams: false, groups: [{ name: '', lines: [{ ...BROWNIES.groups[0].lines[1], amount: '½ cup' }] }] },
  })
  renderAt('/recipes/brownies')
  const grams = await screen.findByRole('checkbox', { name: 'Show grams' })

  fireEvent.click(grams)

  const ingredients = screen.getByRole('region', { name: 'Ingredients' })
  expect(await within(ingredients).findByText('½ cup')).toBeInTheDocument()
  expect(fetch).toHaveBeenLastCalledWith('/recipes/api/recipes/brownies?grams=false', expect.anything())
  expect(grams).not.toBeChecked()
})

test('a choice that fails to load keeps the page and says so', async () => {
  serve({ '': {} })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })

  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('That version couldn’t be loaded')
  expect(screen.getByRole('heading', { level: 1, name: 'Fudgy Brownies' })).toBeInTheDocument()
  await waitFor(() =>
    expect(within(level).getByRole('radio', { name: 'Hobbyist' })).toHaveAttribute('aria-checked', 'true'),
  )
})

test('Keep screen on holds a screen wake lock until turned off', async () => {
  serve({ '': {} })
  const release = vi.fn(() => Promise.resolve())
  const request = vi.fn(() => Promise.resolve({ release }))
  Object.defineProperty(navigator, 'wakeLock', { value: { request }, configurable: true })
  try {
    renderAt('/recipes/brownies')

    fireEvent.click(await screen.findByRole('button', { name: 'Keep screen on' }))

    expect(request).toHaveBeenCalledWith('screen')
    const on = screen.getByRole('button', { name: 'Screen stays on ✓' })
    expect(on).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => expect(request).toHaveBeenCalledTimes(1))
    fireEvent.click(on)
    await waitFor(() => expect(release).toHaveBeenCalled())
  } finally {
    Reflect.deleteProperty(navigator, 'wakeLock')
  }
})

test('a level the recipe has no Revision for is not offered', async () => {
  serve({ '': { levels: ['hobbyist'] } })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  expect(within(level).getAllByRole('radio').map((r) => r.textContent)).toEqual(['Hobbyist'])
})

test('Keep screen on is not offered where the browser cannot do it', async () => {
  serve({ '': {} })
  renderAt('/recipes/brownies')
  await screen.findByRole('heading', { level: 1 })
  expect(screen.queryByRole('button', { name: 'Keep screen on' })).toBeNull()
})

test('a choice refused by the rate limit keeps the page and shows the server’s message', async () => {
  const fetch = serve({ '': {} })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  fetch.mockImplementation(() =>
    Promise.resolve(Response.json({ detail: 'Too many requests. Wait a minute and try again.' }, { status: 429 })),
  )

  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

  const alert = await screen.findByRole('alert')
  expect(alert).toHaveTextContent('Too many requests. Wait a minute and try again. The limit is temporary.')
  expect(screen.getByRole('heading', { level: 1, name: 'Fudgy Brownies' })).toBeInTheDocument()
})

// ---------- The Author's Edit (#56) ----------

test('a Reader with no Author session gets no Edit link', async () => {
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
  expect(screen.queryByRole('link', { name: 'Edit' })).toBeNull()
})

test('the Edit link shows while a Supabase session is kept in this browser', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  try {
    stubFetch(Response.json(BROWNIES))
    renderAt('/recipes/brownies')
    expect(await screen.findByRole('link', { name: 'Edit' })).toHaveAttribute(
      'href',
      '/recipes/admin/edit/brownies',
    )
  } finally {
    localStorage.removeItem('sb-example-auth-token')
  }
})
