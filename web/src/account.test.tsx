import { render, screen } from '@testing-library/react'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import { firstName, hasAuthorSession } from './account'
import { SiteHeader } from './SiteChrome'

vi.mock('./admin/supabase', () => ({ getSupabase: async () => ({}) }))
vi.mock('./admin/adminApi', () => ({ adminFetch: vi.fn() }))

afterEach(() => {
  localStorage.clear()
  sessionStorage.clear()
  vi.clearAllMocks()
})

const header = () =>
  render(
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
  expect(screen.queryByRole('link', { name: 'Add a recipe' })).not.toBeInTheDocument()
  for (const name of ['All recipes', 'Demo']) expect(screen.getByRole('link', { name })).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Dark mode' })).toBeInTheDocument()
  const { adminFetch } = await import('./admin/adminApi')
  expect(adminFetch).not.toHaveBeenCalled()
})

test('a signed-in Author sees their first name and Add a recipe', async () => {
  localStorage.setItem('sb-abcd-auth-token', '{}')
  const { adminFetch } = await import('./admin/adminApi')
  vi.mocked(adminFetch).mockResolvedValue(new Response(JSON.stringify({ byline: 'Nishant Sinha' })))
  header()

  expect(await screen.findByRole('link', { name: 'Nishant: your Kitchen' })).toHaveAttribute('href', '/kitchen')
  expect(screen.getByRole('link', { name: 'Add a recipe' })).toHaveAttribute('href', '/kitchen/new')
  expect(screen.queryByRole('link', { name: 'Sign in' })).not.toBeInTheDocument()
  expect(screen.queryByRole('link', { name: 'Demo' })).not.toBeInTheDocument()
  expect(adminFetch).toHaveBeenCalledWith({}, '/me')
})

test('a session FastAPI refuses shows Sign in', async () => {
  localStorage.setItem('sb-abcd-auth-token', '{}')
  const { adminFetch } = await import('./admin/adminApi')
  vi.mocked(adminFetch).mockResolvedValue(new Response('{}', { status: 401 }))
  header()

  expect(await screen.findByRole('link', { name: 'Sign in' })).toBeInTheDocument()
})
