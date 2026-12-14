import { screen } from '@testing-library/react'
import { renderWithQuery } from './testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from './basePath'
import { routes } from './routes'

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  renderWithQuery(<RouterProvider router={router} />)
}

function stubFetch(response: Promise<Response>) {
  const fetch = vi.fn(() => response)
  vi.stubGlobal('fetch', fetch)
  return fetch
}

afterEach(() => {
  vi.unstubAllGlobals()
})

test('the app lives under /recipes', () => {
  expect(BASE_PATH).toBe('/recipes')
})

test('an unknown /recipes path shows a not-found page linking home', async () => {
  stubFetch(new Promise(() => {}))

  renderAt('/recipes/no/such/page')

  expect(await screen.findByText('Page not found')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Sift & Serve home' })).toHaveAttribute('href', '/recipes')
})

test.each([
  ['/recipes', ['/recipes/kitchen/login']],
  ['/recipes/no/such/page', []],
])('%s links to the Kitchen only to sign in', async (path, kitchenLinks) => {
  stubFetch(Promise.resolve(Response.json({ recipes: [] })))

  renderAt(path)

  await screen.findByRole('heading')
  if (kitchenLinks.length) await screen.findByRole('link', { name: 'Sign in' })
  const hrefs = screen.queryAllByRole('link').map((link) => link.getAttribute('href') ?? '')
  expect(hrefs.filter((href) => href.includes('/kitchen'))).toEqual(kitchenLinks)
  expect(document.head.querySelector('meta[name="robots"]')).toBeNull()
})

test('an old /recipes/admin path opens the same Kitchen page', async () => {
  // Spec §17: the Admin area became the Kitchen; the server redirects too.
  stubFetch(new Promise(() => {}))
  const router = createMemoryRouter(routes, {
    basename: BASE_PATH,
    initialEntries: ['/recipes/admin/reset-password#type=recovery'],
  })
  renderWithQuery(<RouterProvider router={router} />)

  await vi.waitFor(() => expect(router.state.location.pathname).toBe('/recipes/kitchen/reset-password'))
  expect(router.state.location.hash).toBe('#type=recovery')
})
