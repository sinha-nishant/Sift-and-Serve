import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { renderWithQuery } from '../testQuery'
import { MemoryRouter } from 'react-router'
import { expect, test, vi } from 'vitest'
import type { AuthorsList } from './authors'
import { AuthorsView, type AuthorsViewProps } from './AuthorsPage'
import { ResetPasswordView } from './ResetPasswordPage'

// The Admin's Authors page (spec §17, #86, #87, #91).
const LIST: AuthorsList = {
  authors: [
    { user_id: 'admin', byline: 'The Admin', is_admin: true, removed_at: null, recipes: 12 },
    { user_id: 'cook', byline: 'A Cook', is_admin: false, removed_at: null, recipes: 1 },
  ],
  invitations: [{ id: 3, email: 'new@example.com', byline: 'A Newcomer', invited_at: '2026-12-09T06:00:00Z' }],
  waitlist: [{ id: 5, email: 'keen@example.com', name: 'Keen Cook', requested_at: '2026-12-09T06:00:00Z' }],
}

function renderPage(props: Partial<AuthorsViewProps> = {}) {
  const actions = {
    onInvite: vi.fn(() => Promise.resolve()),
    onRevoke: vi.fn(() => Promise.resolve()),
    onRemove: vi.fn(() => Promise.resolve()),
    onApprove: vi.fn(() => Promise.resolve()),
    onDecline: vi.fn(() => Promise.resolve()),
  }
  renderWithQuery(
    <MemoryRouter>
      <AuthorsView
        author={{ kind: 'signed-in', email: 'admin@example.com', byline: 'The Admin', isAdmin: true }}
        list={LIST}
        {...actions}
        {...props}
      />
    </MemoryRouter>,
  )
  return actions
}

test('the Admin invites someone with a Byline', async () => {
  const { onInvite } = renderPage()

  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'friend@example.com' } })
  fireEvent.change(screen.getByLabelText('Byline'), { target: { value: 'A Friend' } })
  fireEvent.click(screen.getByRole('button', { name: 'Invite' }))

  await waitFor(() => expect(onInvite).toHaveBeenCalledWith('friend@example.com', 'A Friend'))
})

test('the Admin revokes an Invitation', async () => {
  const { onRevoke } = renderPage()

  fireEvent.click(within(screen.getByRole('region', { name: 'Invitations' })).getByRole('button', { name: 'Revoke' }))
  await waitFor(() => expect(onRevoke).toHaveBeenCalledWith(3))
})

test('Approve and Decline on a Waitlist request', async () => {
  const { onApprove, onDecline } = renderPage()
  const waitlist = screen.getByRole('region', { name: 'Waitlist' })

  fireEvent.click(within(waitlist).getByRole('button', { name: 'Approve' }))
  await waitFor(() => expect(onApprove).toHaveBeenCalledWith(5))
  fireEvent.click(within(waitlist).getByRole('button', { name: 'Decline' }))
  await waitFor(() => expect(onDecline).toHaveBeenCalledWith(5))
})

test('removing an Author asks first; the Admin has no Remove', async () => {
  const { onRemove } = renderPage()
  vi.spyOn(window, 'confirm').mockReturnValue(true)
  const authors = within(screen.getByRole('region', { name: 'Authors' }))

  expect(authors.getAllByRole('button', { name: 'Remove' })).toHaveLength(1)
  fireEvent.click(authors.getByRole('button', { name: 'Remove' }))

  expect(window.confirm).toHaveBeenCalled()
  await waitFor(() => expect(onRemove).toHaveBeenCalledWith('cook'))
})

test('an Author who isn’t the Admin is refused', () => {
  renderPage({ author: { kind: 'signed-in', email: 'cook@example.com', byline: 'A Cook', isAdmin: false } })

  expect(screen.getByRole('alert')).toHaveTextContent('Only the Admin can do that.')
  expect(screen.queryByRole('region', { name: 'Authors' })).toBeNull()
})

test('an Invitation’s link welcomes the new Author to choose a password', () => {
  renderWithQuery(
    <MemoryRouter>
      <ResetPasswordView
        welcome
        step="new-password"
        error=""
        busy={false}
        code=""
        password=""
        onCodeChange={() => {}}
        onPasswordChange={() => {}}
        onVerify={() => {}}
        onSavePassword={() => {}}
      />
    </MemoryRouter>,
  )

  expect(screen.getByRole('heading', { name: 'Welcome to the Kitchen' })).toBeInTheDocument()
  expect(screen.getByLabelText('Password')).toBeInTheDocument()
})
