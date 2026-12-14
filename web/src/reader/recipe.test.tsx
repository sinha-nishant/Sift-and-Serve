import { act, fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { SIGNED_OUT_EVENT } from '../account'
import { BASE_PATH } from '../basePath'
import { createQueryClient } from '../queryClient'
import { routes } from '../routes'
import { CHAT_BROWNIES, CHAT_ORIGINAL } from './chat/testChatPage'
import type { ChatRecipe, Level, ReaderRecipe } from './recipe'
import { BROWNIES } from './testRecipe'

// A signed-in Author's Supabase client: adminFetch reads the session's token from it.
vi.mock('../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: { access_token: 'token' } } }) } }),
}))

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  renderWithQuery(<RouterProvider router={router} />)
  return router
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
  expect(screen.getByText('By A Cook')).toBeInTheDocument()
  // The Category, linked to it on the home page, and the Author's times, as on the home cards,
  // with a clock for a label. No Makes or Pan: the batch dropdown and Equipment say those.
  expect(screen.getByRole('link', { name: 'Bars and brownies' })).toHaveAttribute(
    'href',
    '/recipes?category=Bars+and+brownies',
  )
  expect(screen.getByText('Time')).toHaveClass('sr-only')
  expect(screen.queryByText('Makes')).toBeNull()
  expect(screen.queryByText('Pan')).toBeNull()
  expect(screen.getByText('About 1 hr (25 min active)')).toBeInTheDocument()
  // The title the server gives the page (spec §11), kept when the web app opens it.
  // Set in an effect, which can run just after the heading appears.
  await waitFor(() => expect(document.title).toBe('Fudgy Brownies · Sift & Serve · Nishant Sinha'))
  expect(screen.getByRole('link', { name: 'Jump to method' })).toHaveAttribute('href', '#method')
  // No photo: the page starts at its title.
  expect(screen.queryByRole('img')).not.toBeInTheDocument()

  const equipment = screen.getByRole('list', { name: 'Special Equipment' })
  expect(within(equipment).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    '8×8 square pan',
    'parchment paper',
  ])
})

test('the recipe page shows the 1600 px photo from Supabase', async () => {
  const photo = {
    large: 'https://ref.supabase.co/storage/v1/object/public/photos/a-1600.webp',
    small: 'https://ref.supabase.co/storage/v1/object/public/photos/a-600.webp',
  }
  stubFetch(Response.json({ ...BROWNIES, photo }))

  renderAt('/recipes/brownies')

  const img = await screen.findByRole('img', { name: 'Fudgy Brownies' })
  expect(img).toHaveAttribute('src', photo.large)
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

test('the method shows numbered steps with sub-steps and what each step needs', async () => {
  stubFetch(Response.json(BROWNIES))

  renderAt('/recipes/brownies')

  const method = await screen.findByRole('region', { name: 'Method' })
  expect(method).toHaveAttribute('id', 'method')
  const [first, second] = within(method).getAllByRole('article')
  expect(first).toHaveAccessibleName('Step 1')
  expect(within(first).getByText('1.1')).toBeInTheDocument()
  const needs = within(first).getByRole('list', { name: 'You’ll need' })
  expect(within(needs).getAllByRole('listitem').map((li) => li.textContent)).toEqual([
    '134 g dark chocolate',
    '½ cup (100 g) coconut oil',
  ])
  // Ingredients named in a step read as plain text (the chips list them); temperatures and
  // times are bold.
  expect(first.querySelector('mark')).toBeNull()
  expect(second).toHaveTextContent('Bake at 350°F (180°C) for 25 minutes.')
  expect(within(second).getByText('350°F (180°C)').tagName).toBe('STRONG')
  expect(within(second).queryByRole('list', { name: 'You’ll need' })).toBeNull()
})

test('tapping a step’s number marks it done, and tapping again undoes it', async () => {
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  const method = await screen.findByRole('region', { name: 'Method' })

  fireEvent.click(within(method).getByRole('button', { name: 'Mark step 1 done' }))
  const done = within(method).getByRole('button', { name: 'Mark step 1 not done' })
  expect(done).toHaveAttribute('aria-pressed', 'true')
  expect(within(method).getByRole('button', { name: 'Mark step 2 done' })).toHaveAttribute('aria-pressed', 'false')

  fireEvent.click(done)
  expect(within(method).getByRole('button', { name: 'Mark step 1 done' })).toBeInTheDocument()
})

test('tapping anywhere on a step marks it done, except on its ingredient chips', async () => {
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  const method = await screen.findByRole('region', { name: 'Method' })
  const first = within(method).getByRole('article', { name: 'Step 1' })

  const chip = within(within(first).getByRole('list', { name: 'You’ll need' })).getAllByRole('listitem')[0]
  fireEvent.click(chip)
  expect(within(method).getByRole('button', { name: 'Mark step 1 done' })).toHaveAttribute('aria-pressed', 'false')

  fireEvent.click(within(first).getByText('1.1'))
  expect(within(method).getByRole('button', { name: 'Mark step 1 not done' })).toHaveAttribute('aria-pressed', 'true')

  fireEvent.click(first)
  expect(within(method).getByRole('button', { name: 'Mark step 1 done' })).toBeInTheDocument()
})

test('the text size is remembered and sets the Ingredients and Method text on a phone', async () => {
  localStorage.clear()
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  const sizes = await screen.findByRole('radiogroup', { name: 'Text size' })
  expect(within(sizes).getByRole('radio', { name: 'Small text' })).toHaveAttribute('aria-checked', 'true')
  const step = () => screen.getByText(/Melt the/).closest('p')

  expect(step()).toHaveClass('text-read-s')
  fireEvent.click(within(sizes).getByRole('radio', { name: 'Large text' }))

  expect(within(sizes).getByRole('radio', { name: 'Large text' })).toHaveAttribute('aria-checked', 'true')
  expect(step()).toHaveClass('text-read-l')
  expect(screen.getAllByRole('list', { name: 'You’ll need' })[0].firstElementChild).toHaveClass('text-base')
  expect(localStorage.getItem('recipes.textSize')).toBe('2')
  fireEvent.click(within(sizes).getByRole('radio', { name: 'Small text' }))
})

test('ingredients can be ticked off as they are measured', async () => {
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  const ingredients = await screen.findByRole('region', { name: 'Ingredients' })

  const chocolate = within(ingredients).getByRole('checkbox', { name: /Dark chocolate/ })
  expect(chocolate).not.toBeChecked()
  fireEvent.click(chocolate)
  expect(chocolate).toBeChecked()
})

test('a draft or unknown slug shows a not-found page linking to /recipes', async () => {
  stubFetch(Response.json({ detail: 'No such recipe.' }, { status: 404 }))

  renderAt('/recipes/not-published-yet')

  expect(await screen.findByRole('heading', { name: 'Recipe not found' })).toBeInTheDocument()
  expect(within(screen.getByRole('main')).getByRole('link', { name: 'All Recipes' })).toHaveAttribute('href', '/recipes')
})

test('the page says so when the recipe cannot be loaded', async () => {
  stubFetch(new Response('Bad Gateway', { status: 502 }))

  renderAt('/recipes/brownies')

  expect(await screen.findByRole('alert')).toHaveTextContent('This Recipe couldn’t be loaded')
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
  expect(screen.getByRole('button', { name: /Batch size/ })).toHaveTextContent('1 · 16 brownies')
  const measurements = screen.getByRole('radiogroup', { name: 'Measurements' })
  expect(within(measurements).getByRole('radio', { name: 'With grams' })).toHaveAttribute('aria-checked', 'true')
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies', expect.anything())
  expect(screen.queryByText(/AI-written/)).toBeNull()
  expect(screen.queryByRole('button', { name: /print/i })).toBeNull()
})

test('Beginner shows its Method with the disclaimer and its Sources, and no thermometer notice', async () => {
  const fetch = serve({
    '': {},
    'level=beginner': {
      level: 'beginner',
      method_sources: [{ url: 'https://example.com/mistakes', title: 'Brownie mistakes' }],
      method: [{ ...BROWNIES.method[0], parts: [{ text: 'Melt the chocolate slowly.' }] }],
    },
    'level=expert': { level: 'expert', headnote: '' },
  })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  // Beginner and Expert load with the page, before either is picked.
  await waitFor(() =>
    expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies?level=beginner', expect.anything()),
  )
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies?level=expert', expect.anything())
  const asked = fetch.mock.calls.length

  fireEvent.click(within(level).getByRole('radio', { name: 'Beginner' }))

  expect(await screen.findByText('Melt the chocolate slowly.')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledTimes(asked)
  expect(within(level).getByRole('radio', { name: 'Beginner' })).toHaveAttribute('aria-checked', 'true')
  // Beginner and Expert say they are AI-written: a badge on each button, a callout above the steps.
  expect(screen.getByText(/Rewritten from the Hobbyist Method\. Amounts, times and temperatures are unchanged\./)).toHaveTextContent(
    'AI-written. Rewritten from the Hobbyist Method.',
  )
  expect(within(within(level).getByRole('radio', { name: 'Beginner' })).getByText('AI')).toBeInTheDocument()
  expect(within(within(level).getByRole('radio', { name: 'Expert' })).getByText('AI')).toBeInTheDocument()
  expect(within(within(level).getByRole('radio', { name: 'Hobbyist' })).queryByText('AI')).toBeNull()
  expect(screen.queryByText(/needs a food thermometer/)).toBeNull()
  const method = screen.getByRole('region', { name: 'Method' })
  expect(within(method).getByRole('link', { name: 'Brownie mistakes' })).toHaveAttribute(
    'href',
    'https://example.com/mistakes',
  )

  // Expert: the disclaimer stays, the Headnote goes, and the warning and Sources are Beginner's.
  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))
  await waitFor(() => expect(screen.queryByText('Dense and dark.')).toBeNull())
  expect(screen.getByText(/Rewritten from the Hobbyist Method/)).toBeInTheDocument()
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
        'Not tested at double size. At this scale it uses a 9×13 rectangular pan instead of the original. Watch the bake and check doneness early.',
    },
  })
  renderAt('/recipes/brownies')
  fireEvent.click(await screen.findByRole('button', { name: /Batch size/ }))
  const scale = screen.getByRole('listbox', { name: /^Batch size/ })
  const double = within(scale).getByRole('option', { name: /^2 · 32 brownies/ })
  expect(double).toHaveTextContent('9×13 rectangular pan · 30–35 minutes')

  fireEvent.click(double)

  expect(await screen.findByRole('button', { name: /Batch size/ })).toHaveTextContent('2 · 32 brownies')
  expect(fetch).toHaveBeenLastCalledWith('/recipes/api/recipes/brownies?scale=2', expect.anything())
  await screen.findByText('Not tested at double size.')
  const warning = screen.getByRole('status')
  expect(warning).toHaveTextContent('Not tested at double size.')
  expect(within(warning).getByText('Not tested at double size.').tagName).toBe('B')
})

test('an unavailable scale is greyed out with its reason, and picking it does nothing', async () => {
  const fetch = serve({ '': {} })
  renderAt('/recipes/brownies')
  fireEvent.click(await screen.findByRole('button', { name: /Batch size/ }))
  const half = within(screen.getByRole('listbox', { name: /^Batch size/ })).getByRole('option', { name: /^½ · / })
  expect(half).toHaveAttribute('aria-disabled', 'true')
  expect(half).toHaveTextContent('No standard pan fits half this recipe')

  fireEvent.click(half)

  expect(half).toHaveAttribute('aria-selected', 'false')
  expect(screen.getByRole('listbox', { name: /^Batch size/ })).toBeInTheDocument()
  // The page at 1×, and its other Levels; nothing for the unavailable ½.
  expect(fetch.mock.calls.filter(([url]) => String(url).includes('scale='))).toEqual([])
})

test('Measurements “As written” asks for the page without grams', async () => {
  const fetch = serve({
    '': {},
    'grams=false': { grams: false, groups: [{ name: '', lines: [{ ...BROWNIES.groups[0].lines[1], amount: '½ cup' }] }] },
  })
  renderAt('/recipes/brownies')
  const measurements = await screen.findByRole('radiogroup', { name: 'Measurements' })

  fireEvent.click(within(measurements).getByRole('radio', { name: 'As written' }))

  const ingredients = screen.getByRole('region', { name: 'Ingredients' })
  expect(await within(ingredients).findByText('½ cup')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies?grams=false', expect.anything())
  expect(within(measurements).getByRole('radio', { name: 'As written' })).toHaveAttribute('aria-checked', 'true')
})

test('Beginner and Expert show a spinner while their Method loads', async () => {
  // Beginner and Expert are asked for with the page and answer only when released.
  const pending: Record<string, (page: Response) => void> = {}
  const release = (page: Response) => pending['/recipes/api/recipes/brownies?level=beginner']!(page)
  const fetch = vi.fn((url: string) =>
    url.includes('level=')
      ? new Promise<Response>((resolve) => (pending[url] = resolve))
      : Promise.resolve(Response.json(BROWNIES)),
  )
  vi.stubGlobal('fetch', fetch)
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  expect(screen.queryByTestId('level-spinner')).toBeNull()

  fireEvent.click(within(level).getByRole('radio', { name: 'Beginner' }))

  const beginner = within(level).getByRole('radio', { name: 'Beginner' })
  expect(within(beginner).getByTestId('level-spinner')).toBeInTheDocument()
  expect(screen.getByRole('status')).toHaveTextContent('Loading the Beginner Method…')

  release(Response.json({ ...BROWNIES, level: 'beginner' }))
  await waitFor(() => expect(screen.queryByTestId('level-spinner')).toBeNull())
  expect(screen.queryByText('Loading the Beginner Method…')).toBeNull()
})

test('picking a Level while it is still loading with the page asks for it once', async () => {
  const pending: Record<string, (page: Response) => void> = {}
  const fetch = vi.fn((url: string) =>
    url.includes('level=')
      ? new Promise<Response>((resolve) => (pending[url] = resolve))
      : Promise.resolve(Response.json(BROWNIES)),
  )
  vi.stubGlobal('fetch', fetch)
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
  const beginner = '/recipes/api/recipes/brownies?level=beginner'
  await waitFor(() => expect(pending[beginner]).toBeDefined())

  fireEvent.click(within(level).getByRole('radio', { name: 'Beginner' }))
  act(() => pending[beginner]!(Response.json({ ...BROWNIES, level: 'beginner' })))

  await waitFor(() => expect(screen.queryByTestId('level-spinner')).toBeNull())
  expect(fetch.mock.calls.filter(([url]) => url === beginner)).toHaveLength(1)
})

test('coming back to a Recipe shows it at once and asks for it again behind it', async () => {
  const fetch = serve({ '': {} })
  const router = renderAt('/recipes/brownies')
  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })

  await act(() => router.navigate('/blondies'))
  const asked = fetch.mock.calls.filter(([url]) => url === '/recipes/api/recipes/brownies').length
  await act(() => router.navigate('/brownies'))

  expect(screen.getByRole('heading', { level: 1, name: 'Fudgy Brownies' })).toBeInTheDocument()
  expect(screen.queryByText('Loading…')).toBeNull()
  await waitFor(() =>
    expect(fetch.mock.calls.filter(([url]) => url === '/recipes/api/recipes/brownies')).toHaveLength(asked + 1),
  )
})

test('a Level loaded in the background is still there long after, with the app’s own cache settings', async () => {
  vi.useFakeTimers({ shouldAdvanceTime: true })
  try {
    const fetch = serve({ '': {}, 'level=expert': { level: 'expert' }, 'level=beginner': { level: 'beginner' } })
    const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: ['/recipes/brownies'] })
    renderWithQuery(<RouterProvider router={router} />, { client: createQueryClient() })
    const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })
    const expert = '/recipes/api/recipes/brownies?level=expert'
    await waitFor(() => expect(fetch.mock.calls.filter(([url]) => url === expert)).toHaveLength(1))

    // Cooking from Hobbyist for ten minutes.
    await act(() => vi.advanceTimersByTimeAsync(10 * 60_000))
    fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

    expect(within(level).getByRole('radio', { name: 'Expert' })).toHaveAttribute('aria-checked', 'true')
    expect(screen.queryByTestId('level-spinner')).toBeNull()
    expect(fetch.mock.calls.filter(([url]) => url === expert)).toHaveLength(1)
  } finally {
    vi.useRealTimers()
  }
})

test('a choice that fails to load keeps the page and says so', async () => {
  serve({ '': {} })
  renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })

  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('That Level couldn’t be loaded')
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
  expect(within(level).getAllByRole('radio').map((r) => r.getAttribute('aria-label'))).toEqual(['Hobbyist'])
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

// Edit asks the API whether this signed-in Author may edit the Recipe: 200 for its Author and the
// Admin, 404 for anyone else.
function serveAuthor(edit: Response) {
  const fetch = vi.fn((url: string) =>
    Promise.resolve(
      url === '/recipes/api/admin/slugs/brownies'
        ? edit.clone()
        : url.startsWith('/recipes/api/admin/')
          ? Response.json({ detail: 'Not here.' }, { status: 404 })
          : Response.json(BROWNIES),
    ),
  )
  vi.stubGlobal('fetch', fetch)
  return fetch
}

test('a Reader with no Author session gets no Edit link and never asks', async () => {
  const fetch = serveAuthor(Response.json({ editable: true }))
  renderAt('/recipes/brownies')
  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
  expect(screen.queryByRole('link', { name: 'Edit' })).toBeNull()
  expect(fetch.mock.calls.map(([url]) => url).filter((url) => url.includes('/api/admin/'))).toEqual([])
})

test('the Recipe’s Author, or the Admin, gets the Edit link', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  try {
    const fetch = serveAuthor(Response.json({ editable: true }))
    renderAt('/recipes/brownies')
    expect(await screen.findByRole('link', { name: 'Edit' })).toHaveAttribute(
      'href',
      '/recipes/kitchen/edit/brownies',
    )
    expect(fetch).toHaveBeenCalledWith('/recipes/api/admin/slugs/brownies', expect.anything())
  } finally {
    localStorage.removeItem('sb-example-auth-token')
  }
})

test('signing out in the header takes Edit away, on the same page', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  try {
    serveAuthor(Response.json({ editable: true }))
    renderAt('/recipes/brownies')
    expect(await screen.findByRole('link', { name: 'Edit' })).toBeInTheDocument()

    act(() => {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
    })
    expect(screen.queryByRole('link', { name: 'Edit' })).toBeNull()
  } finally {
    localStorage.removeItem('sb-example-auth-token')
  }
})

test('another Author signed in on this browser gets no Edit link', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  try {
    const fetch = serveAuthor(Response.json({ detail: 'Not found' }, { status: 404 }))
    renderAt('/recipes/brownies')
    await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/recipes/api/admin/slugs/brownies', expect.anything()))
    await act(async () => {})
    expect(screen.queryByRole('link', { name: 'Edit' })).toBeNull()
  } finally {
    localStorage.removeItem('sb-example-auth-token')
  }
})

test('a link with ?level=beginner opens the Beginner Revision', async () => {
  serve({ '': {}, 'level=beginner': { level: 'beginner', method: [{ ...BROWNIES.method[0], parts: [{ text: 'Melt it gently.' }] }] } })
  renderAt('/recipes/brownies?level=beginner')

  expect(await screen.findByText('Melt it gently.')).toBeInTheDocument()
  const level = screen.getByRole('radiogroup', { name: 'Expertise level' })
  expect(within(level).getByRole('radio', { name: 'Beginner' })).toHaveAttribute('aria-checked', 'true')
})

test('a plain link gets ?level=hobbyist in the address', async () => {
  serve({ '': {} })
  const router = renderAt('/recipes/brownies')
  await waitFor(() => expect(router.state.location.search).toBe('?level=hobbyist'))
  expect(router.state.historyAction).toBe('REPLACE')
})

test('picking a Level puts it in the address', async () => {
  serve({ '': {}, 'level=expert': { level: 'expert' } })
  const router = renderAt('/recipes/brownies')
  const level = await screen.findByRole('radiogroup', { name: 'Expertise level' })

  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

  await waitFor(() => expect(router.state.location.search).toBe('?level=expert'))
})

test('the footer links to the source on GitHub', async () => {
  stubFetch(Response.json(BROWNIES))
  renderAt('/recipes/brownies')
  const link = await screen.findByRole('link', { name: 'Source on GitHub' })
  expect(link).toHaveAttribute('href', 'https://github.com/sinha-nishant/Sift-and-Serve')
  expect(link).toHaveAttribute('target', '_blank')
  expect(screen.getByRole('link', { name: 'Nishant Sinha' })).toHaveAttribute(
    'href',
    'https://www.linkedin.com/in/sinha-nishant/',
  )
})

// ---------- Recipe chat on the page (spec-reader-chat §3.4, §3.8 to §3.10) ----------

type ChatServer = {
  /** `GET .../chat`'s state, or undefined for no chat (404). */
  chat?: { has_edits: boolean; level?: Level; live?: { number: number; published_at: string } }
  /** `chat/page` by view; the Level asked for is set on it. */
  page?: { changed: ChatRecipe; original: ChatRecipe }
  /** A `chat/page` address that answers 503 while this says so. */
  failing?: (url: string) => boolean
}

// The live page, `chat/config` (chat off, so no launcher), the signed-in chat and its page, and
// Start over, by address and method.
function serveChat({ chat, page = { changed: CHAT_BROWNIES, original: CHAT_ORIGINAL }, failing }: ChatServer) {
  const version = CHAT_BROWNIES.version
  const live = chat?.live ?? version
  const fetch = vi.fn((url: string, init: RequestInit = {}) => {
    const [path = '', query = ''] = url.split('?')
    const params = new URLSearchParams(query)
    if (path.endsWith('/chat/config')) return Promise.resolve(Response.json({ available: false }))
    if (path.endsWith('/chat/page')) {
      if (!chat) return Promise.resolve(Response.json({ detail: 'No chat on this Recipe.' }, { status: 404 }))
      if (failing?.(url)) return Promise.resolve(Response.json({ detail: 'Try again.' }, { status: 503 }))
      const body = init.body ? (JSON.parse(String(init.body)) as Record<string, string>) : {}
      const view = (params.get('view') ?? body.view ?? 'changed') as 'changed' | 'original'
      const level = (params.get('level') ?? body.level ?? 'hobbyist') as Level
      const factor = Number(params.get('scale') ?? body.scale ?? 1) as ChatRecipe['factor']
      return Promise.resolve(Response.json({ ...page[view], level, factor, live_version: live }))
    }
    if (path.endsWith('/chat')) {
      if (init.method === 'DELETE') return Promise.resolve(new Response(null, { status: 204 }))
      if (!chat) return Promise.resolve(Response.json({ detail: 'No chat on this Recipe.' }, { status: 404 }))
      return Promise.resolve(
        Response.json({
          messages: [],
          version,
          live_version: live,
          state: {
            level: chat.level ?? 'hobbyist',
            has_edits: chat.has_edits,
            level_states: CHAT_BROWNIES.level_states,
            counts: { chat_used: 1, chat_limit: 10, day_used: 1, day_limit: 15, next_free_in_hours: null },
          },
        }),
      )
    }
    if (path.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
    return Promise.resolve(Response.json({ ...BROWNIES, level: params.get('level') ?? 'hobbyist' }))
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

// The whisk the chat added, as an Equipment tile.
const addedWhisk = (_: string, element: Element | null) =>
  element?.tagName === 'LI' && element.textContent === 'Added: whisk'

const chatPageCalls = (fetch: ReturnType<typeof vi.fn>) =>
  fetch.mock.calls.map(([url]) => String(url)).filter((url) => url.includes('/chat/page'))

async function signedIn(run: () => Promise<void>) {
  localStorage.setItem('sb-example-auth-token', '{}')
  try {
    await run()
  } finally {
    localStorage.removeItem('sb-example-auth-token')
  }
}

test('a signed-in person’s chat with edits flips the page “With my changes” after hydration, with the bar', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: true } })
    renderAt('/recipes/brownies')
    const toggle = await screen.findByRole('radiogroup', { name: 'Recipe' })
    expect(within(toggle).getByRole('radio', { name: 'With my changes' })).toHaveAttribute('aria-checked', 'true')
    expect(await screen.findByText(addedWhisk)).toBeInTheDocument()
    const bar = screen.getByRole('region', { name: 'Changes from a chat' })
    expect(bar).toHaveTextContent('You have changes from a chat. Changes and additions are in sage green.')
    expect(within(bar).getByRole('button', { name: 'Open the chat' })).toBeInTheDocument()
    expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat', expect.anything())
    expect(chatPageCalls(fetch)).toEqual([
      '/recipes/api/recipes/brownies/chat/page?level=hobbyist&scale=1&grams=true&view=changed',
    ])
  })
})

test('the flip opens at the Level the chat’s edits were made', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: true, level: 'beginner' } })
    const router = renderAt('/recipes/brownies')
    await screen.findByRole('radiogroup', { name: 'Recipe' })
    await waitFor(() => expect(router.state.location.search).toBe('?level=beginner'))
    await waitFor(() => expect(chatPageCalls(fetch).at(-1)).toContain('level=beginner'))
  })
})

test('the toggle shows only when the chat has edits', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: false } })
    renderAt('/recipes/brownies')
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat', expect.anything()))
    await act(async () => {})
    expect(screen.queryByRole('radiogroup', { name: 'Recipe' })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Changes from a chat' })).toBeNull()
    expect(document.querySelector('[data-chat-mark]')).toBeNull()
  })
})

test('a Reader with no session and no chat in the tab never asks for a chat page', async () => {
  const fetch = serveChat({})
  renderAt('/recipes/brownies')
  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
  await act(async () => {})
  expect(screen.queryByRole('radiogroup', { name: 'Recipe' })).toBeNull()
  expect(fetch.mock.calls.map(([url]) => String(url)).filter((url) => url.includes('/chat') && !url.endsWith('/config'))).toEqual([])
})

test('“Original” shows the chat’s Version with no marks, and switches back', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: true } })
    renderAt('/recipes/brownies')
    const toggle = await screen.findByRole('radiogroup', { name: 'Recipe' })
    await screen.findByText(addedWhisk)

    fireEvent.click(within(toggle).getByRole('radio', { name: 'Original' }))
    await waitFor(() => expect(document.querySelector('[data-chat-mark]')).toBeNull())
    expect(within(toggle).getByRole('radio', { name: 'Original' })).toHaveAttribute('aria-checked', 'true')
    expect(chatPageCalls(fetch).at(-1)).toContain('view=original')
    expect(screen.queryByText(addedWhisk)).toBeNull()

    fireEvent.click(within(toggle).getByRole('radio', { name: 'With my changes' }))
    expect(await screen.findByText(addedWhisk)).toBeInTheDocument()
  })
})

test('Level and Scale changes fetch the chat page again while “With my changes” is on', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: true } })
    renderAt('/recipes/brownies')
    await screen.findByText(addedWhisk)

    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Expertise level' })).getByRole('radio', { name: 'Beginner' }))
    await waitFor(() =>
      expect(chatPageCalls(fetch).at(-1)).toBe(
        '/recipes/api/recipes/brownies/chat/page?level=beginner&scale=1&grams=true&view=changed',
      ),
    )

    fireEvent.click(screen.getByRole('button', { name: /Batch size/ }))
    fireEvent.click(within(screen.getByRole('listbox', { name: /^Batch size/ })).getByRole('option', { name: /^2 · / }))
    await waitFor(() =>
      expect(chatPageCalls(fetch).at(-1)).toBe(
        '/recipes/api/recipes/brownies/chat/page?level=beginner&scale=2&grams=true&view=changed',
      ),
    )
  })
})

test('a Level picked while “With my changes” is on goes in the address', async () => {
  await signedIn(async () => {
    serveChat({ chat: { has_edits: true } })
    const router = renderAt('/recipes/brownies')
    await screen.findByText(addedWhisk)

    fireEvent.click(within(screen.getByRole('radiogroup', { name: 'Expertise level' })).getByRole('radio', { name: 'Beginner' }))

    await waitFor(() => expect(router.state.location.search).toBe('?level=beginner'))
  })
})

test('a chat page that fails to load keeps the page shown, says so, and the same choice tries again', async () => {
  await signedIn(async () => {
    let down = true
    const fetch = serveChat({ chat: { has_edits: true }, failing: (url) => down && url.includes('level=expert') })
    renderAt('/recipes/brownies')
    await screen.findByText(addedWhisk)
    const level = screen.getByRole('radiogroup', { name: 'Expertise level' })

    fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('That Level couldn’t be loaded')
    expect(screen.getByText(addedWhisk)).toBeInTheDocument()
    await waitFor(() =>
      expect(within(level).getByRole('radio', { name: 'Hobbyist' })).toHaveAttribute('aria-checked', 'true'),
    )
    const asked = chatPageCalls(fetch).length

    down = false
    fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

    await waitFor(() =>
      expect(within(level).getByRole('radio', { name: 'Expert' })).toHaveAttribute('aria-checked', 'true'),
    )
    expect(chatPageCalls(fetch).length).toBe(asked + 1)
    expect(screen.queryByRole('alert')).toBeNull()
  })
})

test('after the Author republished, the Republish bar replaces the return-visit bar', async () => {
  await signedIn(async () => {
    serveChat({ chat: { has_edits: true, live: { number: 2, published_at: '2026-12-14T12:00:00+00:00' } } })
    renderAt('/recipes/brownies')
    const bar = await screen.findByRole('region', { name: 'Recipe updated' })
    expect(bar).toHaveTextContent(
      'The Author updated this recipe on 14 Dec, after your chat. Your changes are on the recipe as it was then.',
    )
    expect(within(bar).getByRole('button', { name: 'Start over on the updated recipe' })).toBeInTheDocument()
    expect(within(bar).getByRole('button', { name: 'Open the chat' })).toBeInTheDocument()
    expect(screen.queryByRole('region', { name: 'Changes from a chat' })).toBeNull()
  })
})

test('“Start over on the updated recipe” clears the chat and the page goes back to the live Recipe', async () => {
  await signedIn(async () => {
    const fetch = serveChat({ chat: { has_edits: true, live: { number: 2, published_at: '2026-12-14T12:00:00+00:00' } } })
    renderAt('/recipes/brownies')
    const bar = await screen.findByRole('region', { name: 'Recipe updated' })
    fireEvent.click(within(bar).getByRole('button', { name: 'Start over on the updated recipe' }))
    await waitFor(() =>
      expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat', expect.objectContaining({ method: 'DELETE' })),
    )
    await waitFor(() => expect(screen.queryByRole('region', { name: 'Recipe updated' })).toBeNull())
    expect(screen.queryByRole('radiogroup', { name: 'Recipe' })).toBeNull()
    expect(document.querySelector('[data-chat-mark]')).toBeNull()
  })
})

test('signing out goes back to the live Original', async () => {
  await signedIn(async () => {
    serveChat({ chat: { has_edits: true } })
    renderAt('/recipes/brownies')
    await screen.findByText(addedWhisk)
    act(() => {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT))
    })
    expect(screen.queryByRole('radiogroup', { name: 'Recipe' })).toBeNull()
    expect(screen.queryByRole('region', { name: 'Changes from a chat' })).toBeNull()
    expect(document.querySelector('[data-chat-mark]')).toBeNull()
  })
})

test('an anonymous tab’s chat with edits flips after a reload, from the blob kept in the tab', async () => {
  sessionStorage.setItem(
    'recipes.chat.brownies',
    JSON.stringify({ blob: 'signed-blob', messages: [], firstLevel: 'hobbyist', editLevel: 'hobbyist' }),
  )
  try {
    const fetch = serveChat({ chat: { has_edits: true } })
    renderAt('/recipes/brownies')
    expect(await screen.findByText(addedWhisk)).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Changes from a chat' })).toBeInTheDocument()
    const post = fetch.mock.calls.find(([url]) => String(url).endsWith('/chat/page'))!
    expect(post[1]).toMatchObject({ method: 'POST' })
    expect(JSON.parse(String((post[1] as RequestInit).body))).toEqual({
      blob: 'signed-blob',
      level: 'hobbyist',
      scale: 1,
      grams: true,
      view: 'changed',
    })
  } finally {
    sessionStorage.clear()
  }
})

const streams = import.meta.glob<string>('./chat/fixtures/*.sse', { query: '?raw', import: 'default', eager: true })

test('after a turn with the chat’s first edits, the page fetches the chat page again and shows “With my changes”', async () => {
  await signedIn(async () => {
    // A laptop: the panel docks.
    vi.stubGlobal('matchMedia', (query: string) => ({ matches: true, media: query, addEventListener() {}, removeEventListener() {} }))
    let turned = false
    const fetch = vi.fn((url: string, init: RequestInit = {}) => {
      const path = url.split('?')[0]!
      const method = init.method ?? 'GET'
      if (path.endsWith('/chat/config'))
        return Promise.resolve(
          Response.json({ available: true, siteKey: 'site-key', day_used: 1, day_limit: 15, next_free_in_hours: null }),
        )
      if (path.endsWith('/chat/page'))
        return Promise.resolve(Response.json({ ...CHAT_BROWNIES, has_edits: turned }))
      if (path.endsWith('/chat') && method === 'POST') {
        turned = true
        return Promise.resolve(
          new Response(streams['./chat/fixtures/tap-with-edits.sse'], { headers: { 'content-type': 'text/event-stream' } }),
        )
      }
      if (path.endsWith('/chat'))
        return Promise.resolve(
          Response.json({
            messages: [
              { id: 'u1', role: 'user', parts: [{ type: 'text', text: 'I don’t have a sieve.' }] },
              { id: 'a1', role: 'assistant', parts: [{ type: 'text', text: 'Skip it or whisk.' }] },
            ],
            version: CHAT_BROWNIES.version,
            live_version: CHAT_BROWNIES.live_version,
            state: {
              level: 'hobbyist',
              has_edits: false,
              level_states: CHAT_BROWNIES.level_states,
              counts: { chat_used: 1, chat_limit: 10, day_used: 1, day_limit: 15, next_free_in_hours: null },
            },
          }),
        )
      if (path.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
      return Promise.resolve(Response.json(BROWNIES))
    })
    vi.stubGlobal('fetch', fetch)
    renderAt('/recipes/brownies')
    fireEvent.click(await screen.findByRole('button', { name: /Ask about the recipe/ }))
    const panel = await screen.findByRole('complementary', { name: 'Recipe chat' })
    await within(panel).findByText('Skip it or whisk.')
    expect(screen.queryByRole('radiogroup', { name: 'Recipe' })).toBeNull()

    fireEvent.change(within(panel).getByRole('textbox', { name: 'Message' }), { target: { value: 'Use a whisk.' } })
    await waitFor(() => expect(within(panel).getByRole('button', { name: 'Send' })).toBeEnabled())
    fireEvent.click(within(panel).getByRole('button', { name: 'Send' }))

    const toggle = await screen.findByRole('radiogroup', { name: 'Recipe' })
    expect(within(toggle).getByRole('radio', { name: 'With my changes' })).toHaveAttribute('aria-checked', 'true')
    expect(await screen.findByText(addedWhisk)).toBeInTheDocument()
    // No return-visit bar: this isn't a return visit.
    expect(screen.queryByRole('region', { name: 'Changes from a chat' })).toBeNull()
  })
})
