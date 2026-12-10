import { fireEvent, render, screen, within } from '@testing-library/react'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import type { Category } from './categories'

// The Author is signed in with TOTP; FastAPI is a fake holding the Categories list.
const fakeClient = {
  auth: {
    getSession: vi.fn(() =>
      Promise.resolve({ data: { session: { access_token: 'aal2-token' } }, error: null }),
    ),
    onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: () => {} } } })),
    mfa: {
      getAuthenticatorAssuranceLevel: vi.fn(() =>
        Promise.resolve({ data: { currentLevel: 'aal2', nextLevel: 'aal2' }, error: null }),
      ),
    },
  },
}
vi.mock('./supabase', () => ({ getSupabase: () => Promise.resolve(fakeClient) }))

let categories: Category[] = []
let isAdmin = true
const listedUrls: string[] = []
const renames: unknown[] = []
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  expect(new Headers(init?.headers).get('Authorization')).toBe('Bearer aal2-token')
  if (url === `${BASE_PATH}/api/admin/me`) {
    return Promise.resolve(
      Response.json({ user_id: 'author', email: 'author@example.com', byline: 'A Cook', is_admin: isAdmin }),
    )
  }
  if (url.startsWith(`${BASE_PATH}/api/admin/recipes`)) {
    listedUrls.push(url.slice(`${BASE_PATH}/api/admin`.length))
    return Promise.resolve(Response.json({ recipes: [], archived: 0 }))
  }
  if (url === `${BASE_PATH}/api/admin/categories`) {
    return Promise.resolve(Response.json({ categories }))
  }
  const rename = url.match(/\/api\/admin\/categories\/(\d+)$/)
  if (rename && init?.method === 'PUT') {
    const { name } = JSON.parse(String(init.body)) as { name: string }
    renames.push({ id: Number(rename[1]), name })
    if (categories.some((c) => c.name.toLowerCase() === name.trim().toLowerCase())) {
      return Promise.resolve(
        Response.json({ detail: `There's already a Category named “${name}”.` }, { status: 409 }),
      )
    }
    const renamed = { ...categories.find((c) => c.id === Number(rename[1]))!, name: name.trim() }
    categories = categories.map((c) => (c.id === renamed.id ? renamed : c))
    return Promise.resolve(Response.json({ category: renamed }))
  }
  return Promise.resolve(Response.json({ detail: 'Not Found' }, { status: 404 }))
})

beforeEach(() => {
  categories = [
    { id: 1, name: 'Breads', recipes: 0, published: 0 },
    { id: 2, name: 'Cookies', recipes: 3, published: 2 },
  ]
  renames.length = 0
  listedUrls.length = 0
  isAdmin = true
  vi.clearAllMocks()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
})

function renderAt(path: string) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  render(<RouterProvider router={router} />)
  return router
}

const row = async (name: string) => (await screen.findByText(name)).closest('li')!

test('the Admin page links to the Categories list', async () => {
  const router = renderAt('/recipes/kitchen')
  // Twice: in the Kitchen's header and among the page's buttons.
  const links = await screen.findAllByRole('link', { name: 'Categories' })
  expect(links).toHaveLength(2)
  fireEvent.click(links[0])
  expect(await screen.findByRole('heading', { name: 'Categories' })).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/recipes/kitchen/categories')
})

test('the list shows every Category with its Recipes, and nothing deletes one', async () => {
  renderAt('/recipes/kitchen/categories')

  expect(within(await row('Breads')).getByText('No recipes yet')).toBeInTheDocument()
  expect(within(await row('Cookies')).getByText('3 recipes, 2 published')).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: /delete|remove/i })).not.toBeInTheDocument()
})

test('the Author renames a Category and the list shows the new name', async () => {
  renderAt('/recipes/kitchen/categories')

  fireEvent.click(within(await row('Cookies')).getByRole('button', { name: 'Rename' }))
  const field = screen.getByLabelText('New name for Cookies')
  expect(field).toHaveValue('Cookies')
  fireEvent.change(field, { target: { value: 'Bar cookies' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(await screen.findByText('Bar cookies')).toBeInTheDocument()
  expect(screen.queryByText('Cookies')).not.toBeInTheDocument()
  expect(renames).toEqual([{ id: 2, name: 'Bar cookies' }])
  expect(screen.getByRole('status')).toHaveTextContent(
    'Renamed to “Bar cookies”. It shows everywhere, including Milestones.',
  )
})

test('a refused rename keeps the form open with the reason', async () => {
  renderAt('/recipes/kitchen/categories')

  fireEvent.click(within(await row('Cookies')).getByRole('button', { name: 'Rename' }))
  fireEvent.change(screen.getByLabelText('New name for Cookies'), { target: { value: 'breads' } })
  fireEvent.click(screen.getByRole('button', { name: 'Save' }))

  expect(await screen.findByRole('alert')).toHaveTextContent("There's already a Category named")
  expect(screen.getByLabelText('New name for Cookies')).toHaveValue('breads')
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
  expect(screen.queryByLabelText('New name for Cookies')).not.toBeInTheDocument()
  expect(screen.getByText('Cookies')).toBeInTheDocument()
})

test('an Author has no Categories: no link to them, and the page says they are the Admin’s', async () => {
  isAdmin = false
  renderAt('/recipes/kitchen')
  expect(await screen.findByText('Signed in as A Cook.')).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Categories' })).not.toBeInTheDocument()

  renderAt('/recipes/kitchen/categories')
  expect(await screen.findByText('Only the Admin can do that.')).toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Cookies' })).not.toBeInTheDocument()
  expect(fetchMock).not.toHaveBeenCalledWith(`${BASE_PATH}/api/admin/categories`, expect.anything())
})

test('each Category opens its Recipes in the Kitchen', async () => {
  const router = renderAt('/recipes/kitchen/categories')

  expect(await row('Cookies')).toBeInTheDocument()
  fireEvent.click(screen.getByRole('link', { name: 'Cookies' }))

  expect(await screen.findByRole('heading', { name: 'Recipes in Cookies' })).toBeInTheDocument()
  expect(router.state.location.search).toBe('?category=2')
  expect(listedUrls).toContain('/recipes?category=2')
  expect(screen.getByRole('link', { name: 'Show all recipes' })).toBeInTheDocument()
})
