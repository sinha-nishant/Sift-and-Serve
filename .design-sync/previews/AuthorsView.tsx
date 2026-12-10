import { AuthorsView } from 'recipes-web'
import { AUTHORS, resolved } from '../samples'

const actions = {
  onInvite: resolved(undefined),
  onRevoke: resolved(undefined),
  onRemove: resolved(undefined),
  onApprove: resolved(undefined),
  onDecline: resolved(undefined),
}
const admin = { kind: 'signed-in', email: 'admin@example.com', byline: 'A Cook', isAdmin: true } as const

export const Authors = () => <AuthorsView author={admin} list={AUTHORS} {...actions} />
export const NoneWaiting = () => (
  <AuthorsView author={admin} list={{ authors: AUTHORS.authors.slice(0, 2), invitations: [], waitlist: [] }} {...actions} />
)
export const LoadingList = () => <AuthorsView author={admin} {...actions} />
export const ListFailed = () => <AuthorsView author={admin} error="The Authors couldn’t be loaded. Try again." {...actions} />
export const NotTheAdmin = () => (
  <AuthorsView author={{ kind: 'signed-in', email: 'ana@example.com', byline: 'Ana Ribeiro', isAdmin: false }} {...actions} />
)
export const Refused = () => <AuthorsView author={{ kind: 'refused', detail: 'Only an Author can use the Kitchen.' }} {...actions} />
export const Loading = () => <AuthorsView author={{ kind: 'loading' }} {...actions} />
