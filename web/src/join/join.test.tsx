import { fireEvent, screen, waitFor } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { MemoryRouter } from 'react-router'
import { afterEach, expect, test, vi } from 'vitest'
import type { TurnstileApi } from '../admin/Turnstile'
import { JoinView } from './JoinPage'

// /recipes/join (spec §17, #87): a Waitlist request with Turnstile's check.
type Options = Parameters<TurnstileApi['render']>[1]
let rendered: Options | undefined
window.turnstile = {
  render: (_el, options) => {
    rendered = options
    return 'widget-1'
  },
  reset: vi.fn(),
  remove: vi.fn(),
}

afterEach(() => {
  rendered = undefined
})

function renderJoin(send = vi.fn(() => Promise.resolve())) {
  renderWithQuery(
    <MemoryRouter>
      <JoinView config={{ available: true, siteKey: 'site-key' }} send={send} />
    </MemoryRouter>,
  )
  return send
}

test('a visitor asks to join once Turnstile passes', async () => {
  const send = renderJoin()
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'keen@example.com' } })
  fireEvent.change(screen.getByLabelText('Your name, as it appears on your Recipes'), { target: { value: 'Keen Cook' } })
  expect(screen.getByRole('button', { name: 'Ask to join' })).toBeDisabled()

  await waitFor(() => expect(rendered).toBeDefined())
  rendered?.callback('token-1')
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask to join' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Ask to join' }))

  await screen.findByRole('status')
  expect(send).toHaveBeenCalledWith('keen@example.com', 'Keen Cook', 'token-1')
})

test('a refusal is shown and the check starts again', async () => {
  renderJoin(vi.fn(() => Promise.reject(new Error('That address has asked 3 times today. Try again tomorrow.'))))
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'keen@example.com' } })
  fireEvent.change(screen.getByLabelText('Your name, as it appears on your Recipes'), { target: { value: 'Keen' } })
  await waitFor(() => expect(rendered).toBeDefined())
  rendered?.callback('token-1')
  await waitFor(() => expect(screen.getByRole('button', { name: 'Ask to join' })).toBeEnabled())
  fireEvent.click(screen.getByRole('button', { name: 'Ask to join' }))

  expect(await screen.findByRole('alert')).toHaveTextContent('3 times today')
  expect(window.turnstile?.reset).toHaveBeenCalledWith('widget-1')
})

test('closed without Turnstile keys', () => {
  renderWithQuery(
    <MemoryRouter>
      <JoinView config={{ available: false, siteKey: null }} send={vi.fn()} />
    </MemoryRouter>,
  )

  expect(screen.getByText('Requests aren’t open right now. Try again another day.')).toBeInTheDocument()
})
