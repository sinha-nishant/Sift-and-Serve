import { fireEvent, screen, waitFor } from '@testing-library/react'
import { queryKeys } from '../queryKeys'
import { renderWithQuery, testQueryClient } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { NEEDS_TOTP } from './signIn'

// supabase-js is replaced by a fake that keeps the Author's sign-in state in memory.
type Level = 'aal1' | 'aal2'
type FakeFactor = { id: string; factor_type: 'totp'; status: 'verified' | 'unverified' }

const auth = {
  session: null as null | { access_token: string },
  level: 'aal1' as Level,
  factors: [] as FakeFactor[],
  goodPassword: 'right-password',
  goodCode: '123456',
  isAdmin: true,
}

const err = (message: string) => ({ message, name: 'AuthApiError' })
const ok = <T,>(data: T) => Promise.resolve({ data, error: null })

const fakeClient = {
  auth: {
    getSession: vi.fn(() => ok({ session: auth.session })),
    signInWithPassword: vi.fn(({ password }: { email: string; password: string }) => {
      if (password !== auth.goodPassword) {
        return Promise.resolve({ data: {}, error: err('Invalid login credentials') })
      }
      auth.session = { access_token: 'aal1-token' }
      auth.level = 'aal1'
      return ok({})
    }),
    signOut: vi.fn(() => {
      auth.session = null
      // supabase-js forgets the saved session, which the header looks for.
      localStorage.removeItem('sb-test-auth-token')
      return Promise.resolve({ error: null })
    }),
    resetPasswordForEmail: vi.fn(() => ok({})),
    updateUser: vi.fn(() => ok({})),
    onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: () => {} } } })),
    mfa: {
      getAuthenticatorAssuranceLevel: vi.fn(() =>
        ok({
          currentLevel: auth.level,
          nextLevel: auth.factors.some((f) => f.status === 'verified') ? 'aal2' : auth.level,
        }),
      ),
      listFactors: vi.fn(() =>
        ok({ all: auth.factors, totp: auth.factors.filter((f) => f.status === 'verified') }),
      ),
      unenroll: vi.fn(({ factorId }: { factorId: string }) => {
        auth.factors = auth.factors.filter((f) => f.id !== factorId)
        return ok({ id: factorId })
      }),
      enroll: vi.fn(() => {
        auth.factors.push({ id: 'new-factor', factor_type: 'totp', status: 'unverified' })
        return ok({
          id: 'new-factor',
          totp: { qr_code: 'data:image/svg+xml;utf-8,<svg/>', secret: 'SECRETKEY', uri: '' },
        })
      }),
      challengeAndVerify: vi.fn(({ factorId, code }: { factorId: string; code: string }) => {
        if (code !== auth.goodCode) {
          return Promise.resolve({ data: null, error: err('Invalid TOTP code entered') })
        }
        auth.factors = auth.factors.map((f) =>
          f.id === factorId ? { ...f, status: 'verified' as const } : f,
        )
        auth.session = { access_token: 'aal2-token' }
        auth.level = 'aal2'
        return ok({})
      }),
    },
  },
}

vi.mock('./supabase', () => ({
  getSupabase: () => Promise.resolve(fakeClient),
  // No Turnstile site key: as on recipes-dev, no widget and no CAPTCHA token (captcha.test.tsx).
  getTurnstileSiteKey: () => Promise.resolve(undefined),
}))

// FastAPI's /admin/me: accepts only the aal2 token.
const fetchMock = vi.fn((url: string, init?: RequestInit) => {
  // The recipe list (recipeList.test.tsx covers it): empty here.
  if (url === `${BASE_PATH}/api/admin/recipes`) {
    return Promise.resolve(Response.json({ recipes: [], archived: 0 }))
  }
  if (url === `${BASE_PATH}/api/admin/allowance`) {
    return Promise.resolve(Response.json({ used: 3, allowance: 20 }))
  }
  expect(url).toBe(`${BASE_PATH}/api/admin/me`)
  const authorization = new Headers(init?.headers).get('Authorization')
  if (authorization === 'Bearer aal2-token') {
    return Promise.resolve(
      Response.json({ user_id: 'author', email: 'author@example.com', byline: 'Ada Admin', is_admin: true }),
    )
  }
  // The Admin needs TOTP; any other Author is in with a password (spec §17).
  if (authorization === 'Bearer aal1-token') {
    return Promise.resolve(
      auth.isAdmin
        ? Response.json({ detail: NEEDS_TOTP }, { status: 403 })
        : Response.json({ user_id: 'cook', email: 'cook@example.com', byline: 'A Cook', is_admin: false }),
    )
  }
  return Promise.resolve(Response.json({ detail: 'no' }, { status: 401 }))
})

beforeEach(() => {
  Object.assign(auth, { session: null, level: 'aal1', factors: [], isAdmin: true })
  vi.clearAllMocks()
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  vi.unstubAllGlobals()
  localStorage.clear()
  sessionStorage.clear()
})

function renderAt(path: string, client = testQueryClient()) {
  const router = createMemoryRouter(routes, { basename: BASE_PATH, initialEntries: [path] })
  renderWithQuery(<RouterProvider router={router} />, { client })
  return router
}

async function enterPassword(password: string) {
  fireEvent.change(await screen.findByLabelText('Email'), {
    target: { value: 'author@example.com' },
  })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: password } })
  fireEvent.click(screen.getByRole('button', { name: 'Sign in' }))
}

async function enterCode(code: string, button: string) {
  fireEvent.change(await screen.findByLabelText('Code from your authenticator app'), {
    target: { value: code },
  })
  fireEvent.click(screen.getByRole('button', { name: button }))
}

test('the Author signs in with password and TOTP and reaches /recipes/kitchen', async () => {
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  const router = renderAt('/recipes/kitchen/login')

  await enterPassword('right-password')
  await enterCode('123456', 'Verify')

  expect(await screen.findByText('Signed in as Ada Admin.')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/recipes/kitchen')
  expect(await screen.findByText('Processing runs this month: 3 of 20')).toBeInTheDocument()
  expect(fakeClient.auth.mfa.challengeAndVerify).toHaveBeenCalledWith({
    factorId: 'factor-1',
    code: '123456',
  })
})

test('on the first sign-in the Author sets up TOTP from a QR code', async () => {
  // A set-up abandoned earlier left an unverified factor behind.
  auth.factors = [{ id: 'stale', factor_type: 'totp', status: 'unverified' }]
  renderAt('/recipes/kitchen/login')

  await enterPassword('right-password')
  fireEvent.click(await screen.findByRole('button', { name: 'Set up authenticator app' }))

  expect(await screen.findByAltText('QR code for your authenticator app')).toHaveAttribute(
    'src',
    'data:image/svg+xml;utf-8,<svg/>',
  )
  expect(screen.getByText('SECRETKEY')).toBeInTheDocument()
  expect(fakeClient.auth.mfa.unenroll).toHaveBeenCalledWith({ factorId: 'stale' })

  await enterCode('123456', 'Turn on two-factor sign-in')

  expect(await screen.findByText('Signed in as Ada Admin.')).toBeInTheDocument()
  expect(auth.factors).toEqual([{ id: 'new-factor', factor_type: 'totp', status: 'verified' }])
})

test('an invited Author signs in with a password alone', async () => {
  auth.isAdmin = false
  const router = renderAt('/recipes/kitchen/login')

  await enterPassword('right-password')

  expect(await screen.findByText('Signed in as A Cook.')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/recipes/kitchen')
  expect(fakeClient.auth.mfa.enroll).not.toHaveBeenCalled()
})

test('a wrong password or code shows the error and stays put', async () => {
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  renderAt('/recipes/kitchen/login')

  await enterPassword('wrong')
  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid login credentials')

  await enterPassword('right-password')
  await enterCode('000000', 'Verify')
  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid TOTP code entered')
  expect(screen.queryByText(/Signed in as/)).not.toBeInTheDocument()
})

test('a new sign-in asks for TOTP again', async () => {
  // A password-only (aal1) session, as after any new sign-in, with TOTP set up.
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  auth.session = { access_token: 'aal1-token' }
  const router = renderAt('/recipes/kitchen')

  expect(await screen.findByLabelText('Code from your authenticator app')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/recipes/kitchen/login')
})

test('/recipes/kitchen without a session goes to sign-in', async () => {
  const router = renderAt('/recipes/kitchen')

  expect(await screen.findByLabelText('Password')).toBeInTheDocument()
  expect(router.state.location.pathname).toBe('/recipes/kitchen/login')
  expect(fetchMock).not.toHaveBeenCalled()
})

test('an existing aal2 session goes straight to /recipes/kitchen, and Sign out in the header ends it', async () => {
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  auth.session = { access_token: 'aal2-token' }
  auth.level = 'aal2'
  // supabase-js's saved session, which the header looks for.
  localStorage.setItem('sb-test-auth-token', '{}')
  const router = renderAt('/recipes/kitchen/login')

  expect(await screen.findByRole('heading', { name: 'Kitchen' })).toBeInTheDocument()
  expect(screen.queryByRole('button', { name: 'Sign out' })).not.toBeInTheDocument()
  fireEvent.click(await screen.findByRole('button', { name: 'Ada: account menu' }))
  fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))

  // The Kitchen has nothing left to show: All Recipes.
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes'))
  expect(fakeClient.auth.signOut).toHaveBeenCalled()
})

test('signing out leaves nothing of the account in the tab: whoever signs in next sees only their own', async () => {
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  auth.session = { access_token: 'aal2-token' }
  auth.level = 'aal2'
  localStorage.setItem('sb-test-auth-token', '{}')
  const client = testQueryClient()
  // A published Recipe the Author looked at: anyone's to see.
  client.setQueryData(queryKeys.recipe('brownies', ''), { kind: 'missing' })
  const router = renderAt('/recipes/kitchen', client)
  expect(await screen.findByText('Processing runs this month: 3 of 20')).toBeInTheDocument()
  await waitFor(() => expect(client.getQueryCache().findAll({ queryKey: queryKeys.recipes })).not.toHaveLength(0))

  fireEvent.click(await screen.findByRole('button', { name: 'Ada: account menu' }))
  fireEvent.click(screen.getByRole('menuitem', { name: 'Sign out' }))
  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes'))

  const left = client.getQueryCache().getAll().map((query) => query.queryKey[0])
  // Who's signed in may be asked again, and answered: nobody.
  expect(client.getQueryData<{ status: number }>(queryKeys.me)?.status ?? 401).toBe(401)
  expect(left).not.toContain('recipes')
  expect(left).not.toContain('allowance')
  expect(client.getQueryData(queryKeys.recipe('brownies', ''))).toEqual({ kind: 'missing' })
})

test('a refusal kept from before TOTP is asked again once the session is aal2', async () => {
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  auth.session = { access_token: 'aal2-token' }
  auth.level = 'aal2'
  const client = testQueryClient()
  // The header asked a moment ago, while the Admin was still between password and code.
  client.setQueryData(queryKeys.me, { status: 403, body: { detail: NEEDS_TOTP } })
  renderAt('/recipes/kitchen', client)

  expect(await screen.findByText('Signed in as Ada Admin.')).toBeInTheDocument()
  expect(fetchMock).toHaveBeenCalledWith(`${BASE_PATH}/api/admin/me`, expect.anything())
})

test('the Admin area says so when the API refuses the account', async () => {
  auth.session = { access_token: 'aal2-token' }
  auth.level = 'aal2'
  fetchMock.mockImplementationOnce(() =>
    Promise.resolve(
      Response.json({ detail: 'Only the Author can use the Admin area.' }, { status: 403 }),
    ),
  )
  renderAt('/recipes/kitchen')

  expect(await screen.findByRole('alert')).toHaveTextContent(
    'Only the Author can use the Admin area.',
  )
})

test('the sign-in page links to the account request page', async () => {
  const router = renderAt('/recipes/kitchen/login')

  fireEvent.click(await screen.findByRole('link', { name: 'Request an account' }))

  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/join'))
})

test('forgot password sends a reset email that lands back on the site', async () => {
  renderAt('/recipes/kitchen/login')

  fireEvent.click(await screen.findByRole('button', { name: 'Forgot your password?' }))
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'author@example.com' } })
  fireEvent.click(screen.getByRole('button', { name: 'Email me a reset link' }))

  expect(await screen.findByText(/a reset link is on its way/)).toBeInTheDocument()
  expect(fakeClient.auth.resetPasswordForEmail).toHaveBeenCalledWith('author@example.com', {
    redirectTo: `${window.location.origin}/recipes/kitchen/reset-password`,
  })
})

test('a reset link on the home page goes on to the reset page', async () => {
  const router = renderAt('/recipes#access_token=x&type=recovery')

  await waitFor(() => expect(router.state.location.pathname).toBe('/recipes/kitchen/reset-password'))
  expect(router.state.location.hash).toBe('#access_token=x&type=recovery')
})

test('the reset page asks for TOTP, then saves the new password', async () => {
  // The link's recovery session is aal1; Supabase wants aal2 to change the password.
  auth.factors = [{ id: 'factor-1', factor_type: 'totp', status: 'verified' }]
  auth.session = { access_token: 'aal1-token' }
  renderAt('/recipes/kitchen/reset-password')

  await enterCode('123456', 'Verify')
  fireEvent.change(await screen.findByLabelText('New password'), {
    target: { value: 'a-new-password' },
  })
  fireEvent.click(screen.getByRole('button', { name: 'Save password' }))

  expect(await screen.findByText('Signed in as Ada Admin.')).toBeInTheDocument()
  expect(fakeClient.auth.updateUser).toHaveBeenCalledWith({ password: 'a-new-password' })
})

test('an invited Author chooses a password before FastAPI hears from them', async () => {
  // The Invitation's link signs them in at aal1; their first request to FastAPI accepts it.
  auth.isAdmin = false
  auth.session = { access_token: 'aal1-token' }
  renderAt('/recipes/kitchen/welcome')

  fireEvent.change(await screen.findByLabelText('Password'), { target: { value: 'a-new-password' } })
  expect(fetchMock).not.toHaveBeenCalled()
  fireEvent.click(screen.getByRole('button', { name: 'Save password' }))

  expect(await screen.findByText('Signed in as A Cook.')).toBeInTheDocument()
  expect(fakeClient.auth.updateUser).toHaveBeenCalledWith({ password: 'a-new-password' })
})

test('the reset page says when the link has expired', async () => {
  renderAt('/recipes/kitchen/reset-password')

  expect(await screen.findByText(/expired or was already used/)).toBeInTheDocument()
})

test.each(['/recipes/kitchen', '/recipes/kitchen/login', '/recipes/kitchen/reset-password'])(
  '%s is noindex',
  async (path) => {
    renderAt(path)

    await waitFor(() =>
      expect(document.head.querySelector('meta[name="robots"]')).toHaveAttribute(
        'content',
        'noindex',
      ),
    )
  },
)
