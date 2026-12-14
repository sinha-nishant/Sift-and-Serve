import { fireEvent, screen } from '@testing-library/react'
import { renderWithQuery } from './testQuery'
import { createMemoryRouter, MemoryRouter, RouterProvider } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { firstName, hasAuthorSession } from './account'
import { SiteHeader } from './SiteChrome'

const signOut = vi.fn(async () => {
  localStorage.removeItem('sb-abcd-auth-token')
  return { error: null }
})
const fakeClient = { auth: { signOut } }
vi.mock('./admin/supabase', () => ({ getSupabase: async () => fakeClient }))
vi.mock('./admin/adminApi', () => ({ adminFetch: vi.fn() }))

afterEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  vi.clearAllMocks()
})

const header = () =>
  renderWithQuery(
    <MemoryRouter>
      <SiteHeader />
    </MemoryRouter>,
  )

test('the first name is the byline’s first word', () => {
  expect(firstName('Nishant Sinha')).toBe('Nishant')
  expect(firstName('  Ada  ')).toBe('Ada')
})

test('a saved session is supabase-js’s auth-token key', () => {
  expect(hasAuthorSession()).toBe(false)
  localStorage.setItem('sb-abcd-auth-token', '{}')
  expect(hasAuthorSession()).toBe(true)
})

test('without a session the header offers Sign in and never asks who is signed in', async () => {
  header()

  expect(await screen.findByRole('link', { name: 'Sign in' })).toHaveAttribute('href', '/kitchen/login')
  expect(screen.queryByRole('link', { name: 'Add a Recipe' })).not.toBeInTheDocument()
  for (const name of ['All Recipes', 'Demo']) expect(screen.getByRole('link', { name })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Dark mode' })).toBeInTheDocument()
  const { adminFetch } = await import('./admin/adminApi')
  expect(adminFetch).not.toHaveBeenCalled()
})

async function signedIn(isAdmin = false) {
  localStorage.setItem('sb-abcd-auth-token', '{}')
  const { adminFetch } = await import('./admin/adminApi')
  vi.mocked(adminFetch).mockResolvedValue(
    new Response(JSON.stringify({ byline: 'Nishant Sinha', email: 'cook@example.com', is_admin: isAdmin })),
  )
  return adminFetch
}

const openMenu = async () => {
  const button = await screen.findByRole('button', { name: 'Nishant: account menu' })
  expect(button).toHaveAttribute('aria-expanded', 'false')
  fireEvent.click(button)
  expect(button).toHaveAttribute('aria-expanded', 'true')
}

test('a signed-in Author sees their first name and Add a Recipe', async () => {
  const adminFetch = await signedIn()
  header()

  expect(await screen.findByRole('button', { name: 'Nishant: account menu' })).toBeInTheDocument()
  expect(screen.getByRole('link', { name: 'Add a Recipe' })).toHaveAttribute('href', '/kitchen/new')
  expect(screen.queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Demo' })).not.toBeInTheDocument()
  expect(adminFetch).toHaveBeenCalledWith(fakeClient, '/me')
})

test('whoever on the page wants to know who is signed in, FastAPI is asked once', async () => {
  const adminFetch = await signedIn()
  renderWithQuery(
    <MemoryRouter>
      <SiteHeader />
      <SiteHeader kitchen />
    </MemoryRouter>,
  )

  expect(await screen.findAllByRole('button', { name: 'Nishant: account menu' })).toHaveLength(2)
  expect(adminFetch).toHaveBeenCalledTimes(1)
})

test('an Author’s name opens a menu: Your Kitchen and Sign out, with their email', async () => {
  await signedIn()
  header()
  await openMenu()

  expect(screen.getByRole('menuitem', { name: 'Your Kitchen' })).toHaveAttribute('href', '/kitchen')
  expect(screen.getByRole('menuitem', { name: 'Sign out' })).toBeInTheDocument()
  expect(screen.getByText('Signed in as cook@example.com')).toBeInTheDocument()
  expect(screen.queryByRole('menuitem', { name: 'Categories' })).not.toBeInTheDocument()
  expect(screen.queryByRole('menuitem', { name: 'Authors' })).not.toBeInTheDocument()

  fireEvent.keyDown(screen.getByRole('menu'), { key: 'Escape' })
  expect(screen.queryByRole('menuitem', { name: 'Your Kitchen' })).not.toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Nishant: account menu' })).toHaveFocus()
})

test('the Admin’s menu adds Categories and Authors and says Admin', async () => {
  await signedIn(true)
  header()
  await openMenu()

  expect(screen.getByRole('menuitem', { name: 'Categories' })).toHaveAttribute('href', '/kitchen/categories')
  expect(screen.getByRole('menuitem', { name: 'Authors' })).toHaveAttribute('href', '/kitchen/authors')
  expect(screen.getByText('Signed in as cook@example.com · Admin')).toBeInTheDocument()
})

test('Sign out on a Reader page stays on the page, signed out', async () => {
  await signedIn()
  const router = createMemoryRouter([{ path: '*', element: <SiteHeader /> }], { initialEntries: ['/brownies'] })
  renderWithQuery(<RouterProvider router={router} />)
  await openMenu()
  fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))

  expect(await screen.findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
  expect(signOut).toHaveBeenCalled()
  expect(router.state.location.pathname).toBe('/brownies')
  expect(sessionStorage.length).toBe(0)
})

test('Sign out in the Kitchen goes to All Recipes', async () => {
  await signedIn()
  const router = createMemoryRouter(
    [
      { path: '/kitchen', element: <SiteHeader kitchen /> },
      { path: '/', element: <p>Home</p> },
    ],
    { initialEntries: ['/kitchen'] },
  )
  renderWithQuery(<RouterProvider router={router} />)
  await openMenu()
  fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))

  expect(await screen.findByText('Home')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/')
})

test('a session FastAPI refuses shows Sign in', async () => {
  localStorage.setItem('sb-abcd-auth-token', '{}')
  const { adminFetch } = await import('./admin/adminApi')
  vi.mocked(adminFetch).mockResolvedValue(new Response('{}', { status: 401 }))
  header()

  expect(await screen.findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
})
