import { act, fireEvent, screen, waitFor } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { createMemoryRouter, RouterProvider } from 'react-router'
import { afterEach, beforeEach, expect, test, vi } from 'vitest'
import { BASE_PATH } from '../basePath'
import { routes } from '../routes'
import { Turnstile, TURNSTILE_SCRIPT, type TurnstileApi } from './Turnstile'

// The sign-in and forgot-password forms with Supabase Auth's CAPTCHA on: a Turnstile site key
// from /recipes/api/auth-config, and a fake `window.turnstile` standing in for Cloudflare's.

const config = { siteKey: undefined as string | undefined }

const fakeClient = {
  auth: {
    getSession: vi.fn(() => Promise.resolve({ data: { session: null }, error: null })),
    signInWithPassword: vi.fn(() =>
      Promise.resolve({ data: {}, error: { message: 'Invalid login credentials' } }),
    ),
    resetPasswordForEmail: vi.fn(() => Promise.resolve({ data: {}, error: null })),
    onAuthStateChange: vi.fn(() => ({ data: { subscription: { unsubscribe: () => {} } } })),
  },
}

vi.mock('./supabase', () => ({
  getSupabase: () => Promise.resolve(fakeClient),
  getTurnstileSiteKey: () => Promise.resolve(config.siteKey),
}))

type Options = Parameters<TurnstileApi['render']>[1]
let widget: Options | undefined
const turnstile = {
  render: vi.fn((_container: HTMLElement, options: Options) => {
    widget = options
    return 'widget-1'
  }),
  reset: vi.fn(),
  remove: vi.fn(),
}

beforeEach(() => {
  vi.clearAllMocks()
  config.siteKey = '1x00000000000000000000AA'
  widget = undefined
  window.turnstile = turnstile
})

afterEach(() => {
  delete window.turnstile
  document.head.querySelectorAll('script').forEach((script) => script.remove())
})

function renderLogin() {
  const router = createMemoryRouter(routes, {
    basename: BASE_PATH,
    initialEntries: ['/recipes/kitchen/login'],
  })
  renderWithQuery(<RouterProvider router={router} />)
}

// Cloudflare calls these outside React.
const pass = (token: string) => act(() => widget!.callback(token))

async function fillIn() {
  fireEvent.change(await screen.findByLabelText('Email'), {
    target: { value: 'author@example.com' },
  })
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'pw' } })
}

test('sign-in waits for a Turnstile token, sends it, and needs a new one for each attempt', async () => {
  renderLogin()
  await fillIn()
  const signIn = screen.getByRole('button', { name: 'Sign in' })

  await waitFor(() => expect(turnstile.render).toHaveBeenCalledTimes(1))
  expect(widget!.sitekey).toBe('1x00000000000000000000AA')
  expect(widget!.appearance).toBe('interaction-only')
  expect(signIn).toBeDisabled()

  await pass('token-1')
  expect(signIn).toBeEnabled()
  fireEvent.click(signIn)

  expect(await screen.findByRole('alert')).toHaveTextContent('Invalid login credentials')
  expect(fakeClient.auth.signInWithPassword).toHaveBeenCalledWith({
    email: 'author@example.com',
    password: 'pw',
    options: { captchaToken: 'token-1' },
  })
  // The used token is gone: the widget starts over and the button waits again.
  expect(turnstile.reset).toHaveBeenCalledWith('widget-1')
  expect(signIn).toBeDisabled()

  await pass('token-2')
  fireEvent.click(signIn)
  await waitFor(() => expect(fakeClient.auth.signInWithPassword).toHaveBeenCalledTimes(2))
  expect(fakeClient.auth.signInWithPassword).toHaveBeenLastCalledWith(
    expect.objectContaining({ options: { captchaToken: 'token-2' } }),
  )
})

test('the forgot-password form sends its own token with the reset request', async () => {
  renderLogin()
  fireEvent.click(await screen.findByRole('button', { name: 'Forgot your password?' }))
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'author@example.com' } })
  const send = screen.getByRole('button', { name: 'Email me a reset link' })

  // The sign-in form's widget went with it; this form has a new one.
  await waitFor(() => expect(turnstile.render).toHaveBeenCalledTimes(2))
  expect(turnstile.remove).toHaveBeenCalledWith('widget-1')
  expect(send).toBeDisabled()

  await pass('reset-token')
  fireEvent.click(send)

  expect(await screen.findByText(/a reset link is on its way/)).toBeInTheDocument()
  expect(fakeClient.auth.resetPasswordForEmail).toHaveBeenCalledWith('author@example.com', {
    redirectTo: `${window.location.origin}/recipes/kitchen/reset-password`,
    captchaToken: 'reset-token',
  })
})

test('a failed or expired check says so and offers a retry', async () => {
  renderLogin()
  await fillIn()
  const signIn = screen.getByRole('button', { name: 'Sign in' })
  await waitFor(() => expect(turnstile.render).toHaveBeenCalledTimes(1))

  await pass('token-1')
  act(() => widget!['expired-callback']())
  expect(screen.getByText("The check that you're not a bot expired.")).toBeInTheDocument()
  expect(signIn).toBeDisabled()

  let handled = false
  act(() => {
    handled = widget!['error-callback']('300030')
  })
  expect(handled).toBe(true)
  expect(screen.getByText("The check that you're not a bot failed.")).toBeInTheDocument()

  fireEvent.click(screen.getByRole('button', { name: 'Try again' }))
  await waitFor(() => expect(turnstile.render).toHaveBeenCalledTimes(2))
  expect(turnstile.remove).toHaveBeenCalledWith('widget-1')
  expect(screen.queryByText(/not a bot/)).not.toBeInTheDocument()

  await pass('token-2')
  expect(signIn).toBeEnabled()
})

test("the login page loads Cloudflare's script, and says so when it can't", async () => {
  delete window.turnstile
  renderLogin()

  const script = await waitFor(() => {
    const found = document.head.querySelector<HTMLScriptElement>(`script[src="${TURNSTILE_SCRIPT}"]`)
    expect(found).not.toBeNull()
    return found!
  })
  act(() => script.dispatchEvent(new Event('error')))

  expect(await screen.findByText("The check that you're not a bot didn't load.")).toBeInTheDocument()
  expect(screen.getByRole('button', { name: 'Sign in' })).toBeDisabled()
})

test('with no site key there is no widget, no script and no token', async () => {
  config.siteKey = undefined
  delete window.turnstile
  renderLogin()
  await fillIn()

  const signIn = screen.getByRole('button', { name: 'Sign in' })
  expect(signIn).toBeEnabled()
  fireEvent.click(signIn)

  await waitFor(() =>
    expect(fakeClient.auth.signInWithPassword).toHaveBeenCalledWith({
      email: 'author@example.com',
      password: 'pw',
    }),
  )
  expect(document.querySelector('script[src*="challenges.cloudflare.com"]')).toBeNull()
})

test("a failed check's message takes the classes it is given (Recipe chat's corner card pads it)", async () => {
  delete window.turnstile
  renderWithQuery(<Turnstile siteKey="site-key" onToken={() => {}} problemClassName="px-4" />)
  const script = await waitFor(() => {
    const found = document.head.querySelector<HTMLScriptElement>(`script[src="${TURNSTILE_SCRIPT}"]`)
    expect(found).not.toBeNull()
    return found!
  })
  act(() => script.dispatchEvent(new Event('error')))
  const message = await screen.findByText("The check that you're not a bot didn't load.")
  expect(message.parentElement).toHaveClass('px-4')
})
