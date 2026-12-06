import { render, screen } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from './basePath'
import { routes } from './routes'

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  render(<RouterProvider router={router} />)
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

test('/recipes shows the API health response', async () => {
  const fetch = stubFetch(Promise.resolve(Response.json({ status: 'ok' })))

  renderAt('/recipes')

  expect(await screen.findByText('API health: ok')).toBeInTheDocument()
  expect(fetch).toHaveBeenCalledWith('/recipes/api/health', expect.anything())
})

test('/recipes says so when the API is unreachable', async () => {
  stubFetch(Promise.resolve(new Response('Bad Gateway', { status: 502 })))

  renderAt('/recipes')

  expect(await screen.findByText('API health: unreachable (HTTP 502)')).toBeInTheDocument()
})

test('an unknown /recipes path shows a not-found page linking home', async () => {
  stubFetch(new Promise(() => {}))

  renderAt('/recipes/no-such-page')

  expect(await screen.findByText('Page not found')).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Recipes home' })).toHaveAttribute('href', '/recipes')
})

test.each(['/recipes', '/recipes/no-such-page'])('%s never links to the Admin area', async (path) => {
  stubFetch(Promise.resolve(Response.json({ status: 'ok' })))

  renderAt(path)

  await screen.findByRole('heading')
  const hrefs = screen.queryAllByRole('link').map((link) => link.getAttribute('href') ?? '')
  expect(hrefs.filter((href) => href.includes('/admin'))).toEqual([])
  expect(document.head.querySelector('meta[name="robots"]')).toBeNull()
})
