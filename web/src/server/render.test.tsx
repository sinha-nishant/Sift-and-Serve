import { act, fireEvent, render, screen, within } from '@testing-library/react'
import { hydrateRoot, type Root } from 'react-dom/client'
import { createMemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { App } from '../App'
import { BASE_PATH } from '../basePath'
import { INITIAL_RECIPE_ID, readInitialRecipe } from '../reader/initialRecipe'
import type { ReaderRecipe } from '../reader/recipe'
import { CHAT_BROWNIES } from '../reader/chat/testChatPage'
import { BROWNIES } from '../reader/testRecipe'
import { routes } from '../routes'
import { renderRecipePage } from './render'

// #82: a Recipe's page is rendered on the server from the same components, and the browser
// hydrates it from the embedded page without asking the API again.

function routerAt(slug: string) {
  return createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [`${BASE_PATH}/${slug}`] })
}

// A signed-in Author's Supabase client: adminFetch reads the session's token from it.
vi.mock('../admin/supabase', () => ({
  getSupabase: async () => ({ auth: { getSession: async () => ({ data: { session: { access_token: 'token' } } }) } }),
}))

function stubFetch(page: ReaderRecipe = BROWNIES, chat: { available: boolean; siteKey: string | null } = { available: false, siteKey: null }) {
  const fetch = vi.fn((url: string) => {
    if (url === `/recipes/api/recipes/${page.slug}/chat/config`)
      return Promise.resolve(Response.json({ day_used: 0, day_limit: 15, next_free_in_hours: null, ...chat }))
    // This Recipe is the signed-in Author's; who's signed in isn't asked about here.
    if (url === '/recipes/api/admin/slugs/brownies') return Promise.resolve(Response.json({ editable: true }))
    if (url.startsWith('/recipes/api/admin/')) return Promise.resolve(Response.json({}, { status: 404 }))
    const level = new URLSearchParams(url.split('?')[1] ?? '').get('level') ?? 'hobbyist'
    return Promise.resolve(Response.json({ ...page, level, headnote: level === 'expert' ? '' : page.headnote }))
  })
  vi.stubGlobal('fetch', fetch)
  return fetch
}

let hydrated: Root | undefined
let container: HTMLElement | undefined

// The server's HTML in a page, hydrated as main.tsx does; React's hydration complaints collected.
async function hydrate(page: ReaderRecipe) {
  container = document.createElement('div')
  container.innerHTML = renderRecipePage(page)
  document.body.append(container)
  const before = container.innerHTML
  const errors: unknown[] = []
  const router = routerAt(page.slug)
  const consoleError = vi.spyOn(console, 'error').mockImplementation((...args) => errors.push(args))
  await act(async () => {
    hydrated = hydrateRoot(container!, <App router={router} initialRecipe={page} />, {
      onRecoverableError: (error) => errors.push(error),
    })
  })
  consoleError.mockRestore()
  return { errors, before, container, router }
}

afterEach(() => {
  act(() => hydrated?.unmount())
  hydrated = undefined
  container?.remove()
  container = undefined
  vi.unstubAllGlobals()
  localStorage.clear()
})

test('the server’s HTML holds the title, headnote, ingredients and Hobbyist steps', () => {
  const html = renderRecipePage(BROWNIES)
  const page = document.createElement('div')
  page.innerHTML = html

  const text = page.textContent ?? ''
  expect(within(page).getByRole('heading', { level: 1 })).toHaveTextContent('Fudgy Brownies')
  expect(text).toContain('Dense and dark.')
  expect(text).toContain('134 g')
  expect(text).toContain('Dark chocolate')
  expect(text).toContain('Salt, to taste')
  expect(text).toContain('Melt the chocolate.')
  expect(text).toContain('Bake at 350°F (180°C) for 25 minutes.')
  expect(text).not.toContain('Loading')
})

test('the server’s HTML is what the app shows once it has loaded the recipe', async () => {
  stubFetch()
  const { container } = render(<App router={routerAt('brownies')} />)
  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
  const server = document.createElement('div')
  server.innerHTML = renderRecipePage(BROWNIES)

  // The same elements, attributes and text (in any attribute order), React’s <!-- --> aside.
  expect(comparable(server).isEqualNode(comparable(container))).toBe(true)
})

function comparable(element: HTMLElement): HTMLElement {
  const copy = element.cloneNode(true) as HTMLElement
  const walker = document.createTreeWalker(copy, NodeFilter.SHOW_COMMENT)
  const comments: Node[] = []
  while (walker.nextNode()) comments.push(walker.currentNode)
  comments.forEach((comment) => comment.parentNode?.removeChild(comment))
  // Who's signed in is filled in by the browser only.
  copy.querySelectorAll('[data-account]').forEach((slot) => slot.replaceChildren())
  copy.normalize()
  return copy
}

test('the browser hydrates the server’s HTML with no mismatch and no request for the recipe', async () => {
  const fetch = stubFetch()

  const { errors, before, container } = await hydrate(BROWNIES)

  expect(errors).toEqual([])
  // Only the other Expertise Levels load (with the page); the page itself is the server's.
  // ...and, once hydrated, whether Recipe chat is on (spec-reader-chat §3.1).
  expect(fetch.mock.calls.map(([url]) => String(url)).filter((url) => !url.includes('level='))).toEqual([
    '/recipes/api/recipes/brownies/chat/config',
  ])
  // The same page, the header's account slot aside (filled in once the browser has looked).
  const server = document.createElement('div')
  server.innerHTML = before
  expect(comparable(container).innerHTML).toBe(comparable(server).innerHTML)
  await act(async () => {})
  expect(document.title).toBe('Fudgy Brownies · Sift & Serve · Nishant Sinha')
})

// Recipe chat (spec-reader-chat §3.1, §14.1): nothing of it is in the server's HTML; the corner
// button (or the phone's peek bar) appears only after hydration, once chat/config says chat is on.
test('the server’s HTML has no corner button, peek bar or chat code, and hydrating adds the button when chat is on', async () => {
  const html = renderRecipePage(BROWNIES)
  expect(html).not.toContain('Ask about the recipe')
  expect(html).not.toMatch(/chat/i)

  stubFetch(BROWNIES, { available: true, siteKey: 'site-key' })
  const { errors, container } = await hydrate(BROWNIES)
  expect(errors).toEqual([])
  expect(await within(container).findByRole('button', { name: /Ask about the recipe/ })).toBeInTheDocument()
  expect(within(container).queryByRole('complementary', { name: 'Recipe chat' })).toBeNull()
})

test('hydrating with chat off adds nothing', async () => {
  const fetch = stubFetch()
  const { container } = await hydrate(BROWNIES)
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat/config', expect.anything()))
  await act(async () => {})
  expect(within(container).queryByText(/Ask about the recipe/)).toBeNull()
})

test('after hydrating, Level, scale and grams still ask the API', async () => {
  const fetch = stubFetch()
  const { container } = await hydrate(BROWNIES)
  const level = within(container).getByRole('radiogroup', { name: 'Expertise level' })

  fireEvent.click(within(level).getByRole('radio', { name: 'Expert' }))

  await within(container).findByText(/Rewritten from the Hobbyist Method/)
  // The Expert page was asked for (quietly, with the page); Recipe chat's config call aside.
  expect(fetch.mock.calls.map(([url]) => url).filter((url) => !url.includes('/chat/'))).toContain(
    '/recipes/api/recipes/brownies?level=expert',
  )
  await vi.waitFor(() => expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies/chat/config', expect.anything()))
  fireEvent.click(within(container).getByRole('button', { name: /Batch size/ }))
  fireEvent.click(within(container).getByRole('option', { name: /^2 · / }))
  expect(fetch).toHaveBeenLastCalledWith('/recipes/api/recipes/brownies?level=expert&scale=2', expect.anything())
  fireEvent.click(within(container).getByRole('radio', { name: 'As written' }))
  expect(fetch).toHaveBeenLastCalledWith(
    '/recipes/api/recipes/brownies?level=expert&scale=2&grams=false',
    expect.anything(),
  )
})

test('the Author’s Edit link and Keep screen on appear after hydrating, without a mismatch', async () => {
  localStorage.setItem('sb-example-auth-token', '{}')
  Object.defineProperty(navigator, 'wakeLock', { value: { request: vi.fn() }, configurable: true })
  try {
    stubFetch()
    // Neither is in the server's HTML: the server can't know.
    expect(renderRecipePage(BROWNIES)).not.toContain('Keep screen on')
    expect(renderRecipePage(BROWNIES)).not.toContain('kitchen/edit')

    const { errors, container } = await hydrate(BROWNIES)

    expect(errors).toEqual([])
    // Edit once the API says this Author may edit the Recipe.
    expect(await within(container).findByRole('link', { name: 'Edit' })).toHaveAttribute(
      'href',
      '/recipes/kitchen/edit/brownies',
    )
    expect(within(container).getByRole('button', { name: 'Keep screen on' })).toBeInTheDocument()
  } finally {
    Reflect.deleteProperty(navigator, 'wakeLock')
  }
})

test('text is escaped: a <script> in a step is shown, never run', () => {
  const nasty = '</p><script>alert(1)</script>'
  const html = renderRecipePage({
    ...BROWNIES,
    title: nasty,
    method: [{ ...BROWNIES.method[0], parts: [{ text: nasty }] }],
  })

  expect(html).not.toContain('<script')
  expect(html).toContain('&lt;script&gt;alert(1)&lt;/script&gt;')
})

test('the embedded page is read from its <script>, and anything else is no page', () => {
  const script = document.createElement('script')
  script.id = INITIAL_RECIPE_ID
  script.type = 'application/json'
  script.textContent = JSON.stringify(BROWNIES)
  document.body.append(script)
  try {
    expect(readInitialRecipe()).toEqual(BROWNIES)
    script.textContent = '{not json'
    expect(readInitialRecipe()).toBeUndefined()
    script.remove()
    expect(readInitialRecipe()).toBeUndefined()
  } finally {
    script.remove()
  }
})

test('a page for another slug, or not at the defaults, is not used for the first view', async () => {
  const fetch = stubFetch()

  render(<App router={routerAt('brownies')} initialRecipe={{ ...BROWNIES, slug: 'blondies' }} />)

  await screen.findByRole('heading', { level: 1, name: 'Fudgy Brownies' })
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies', expect.anything())
})

test('once the reader moves on, coming back to the Recipe asks the API for it again', async () => {
  const fetch = stubFetch()
  const { router } = await hydrate(BROWNIES)

  await act(() => router.navigate("/blondies"))
  await act(() => router.navigate("/brownies"))

  // The embedded page was for the first view only: after an edit and a republish it is stale.
  expect(fetch).toHaveBeenCalledWith('/recipes/api/recipes/brownies', expect.anything())
})

// Recipe chat's page side (spec-reader-chat §3.10): the server renders the live Original for
// everyone; a chat's toggle, bars and marks come only after hydration.
test('the server render has no chat toggle, bars or marks, and a tab’s chat flips only after hydrating', async () => {
  const html = renderRecipePage(BROWNIES)
  expect(html).not.toContain('data-chat-mark')
  expect(html).not.toContain('With my changes')
  expect(html).not.toContain('You have changes from a chat')
  expect(html).not.toContain('The Author updated this recipe')

  sessionStorage.setItem(
    'recipes.chat.brownies',
    JSON.stringify({ blob: 'signed-blob', messages: [], firstLevel: 'hobbyist', editLevel: 'hobbyist' }),
  )
  try {
    vi.stubGlobal(
      'fetch',
      vi.fn((url: string) => {
        if (url.endsWith('/chat/config')) return Promise.resolve(Response.json({ available: false }))
        if (url.endsWith('/chat/page')) return Promise.resolve(Response.json(CHAT_BROWNIES))
        return Promise.resolve(Response.json(BROWNIES))
      }),
    )
    const { errors, container } = await hydrate(BROWNIES)
    expect(errors).toEqual([])
    expect(await within(container).findByRole('radiogroup', { name: 'Recipe' })).toBeInTheDocument()
    expect(within(container).getByRole('region', { name: 'Changes from a chat' })).toBeInTheDocument()
    expect(container.querySelector('[data-chat-mark]')).not.toBeNull()
  } finally {
    sessionStorage.clear()
  }
})
