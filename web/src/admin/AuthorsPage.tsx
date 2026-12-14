import type { SupabaseClient } from '@supabase/supabase-js'
import { skipToken, useQuery, useQueryClient } from '@tanstack/react-query'
import { useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { queryKeys } from '../queryKeys'
import {
  approveRequest,
  declineRequest,
  fetchAuthors,
  invite,
  removeAuthor,
  revokeInvitation,
  type AuthorsList,
} from './authors'
import { errorMessage } from './signIn'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { inputClass } from '../surfaces'
import { useAuthor, type AuthorStatus } from './useAuthor'
import { useAction } from '../useAction'

// `/recipes/kitchen/authors` (spec §17): the Admin's Authors, Invitations and Waitlist requests.
export function AuthorsPage() {
  const author = useAuthor()
  const supabase = author.kind === 'signed-in' && author.isAdmin ? author.supabase : undefined
  const queryClient = useQueryClient()
  const listed = useQuery({
    queryKey: queryKeys.authors,
    queryFn: supabase ? () => fetchAuthors(supabase) : skipToken,
  })
  const error = listed.error ? errorMessage(listed.error) : ''

  // Each action, then the page as it now is (a failed reload shows as the page's error).
  const act = (action: (client: SupabaseClient) => Promise<void>) => async () => {
    if (!supabase) throw new Error('Sign in again first.')
    await action(supabase)
    await queryClient.invalidateQueries({ queryKey: queryKeys.authors })
  }

  return (
    <AuthorsView
      author={author}
      list={listed.data}
      error={error}
      onInvite={(email, byline) => act((c) => invite(c, email, byline))()}
      onRevoke={(id) => act((c) => revokeInvitation(c, id))()}
      onRemove={(userId) => act((c) => removeAuthor(c, userId))()}
      onApprove={(id) => act((c) => approveRequest(c, id))()}
      onDecline={(id) => act((c) => declineRequest(c, id))()}
    />
  )
}

export type AuthorsViewProps = {
  author: AuthorStatus
  /** undefined while loading. */
  list?: AuthorsList
  error?: string
  onInvite: (email: string, byline: string) => Promise<void>
  onRevoke: (id: number) => Promise<void>
  onRemove: (userId: string) => Promise<void>
  onApprove: (id: number) => Promise<void>
  onDecline: (id: number) => Promise<void>
}

export function AuthorsView({ author, list, error = '', ...actions }: AuthorsViewProps) {
  return (
    <AdminFrame title="Authors" wide nav>
      <p>
        <Link className="text-sm underline" to="/kitchen">
          Kitchen
        </Link>
      </p>
      {author.kind === 'loading' && <p className="text-muted">Loading…</p>}
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {author.kind === 'signed-in' && author.isAdmin !== true && <ErrorText error="Only the Admin can do that." />}
      {author.kind === 'signed-in' && author.isAdmin === true && (
        <>
          <ErrorText error={error} />
          {!list && !error && <p className="text-muted">Loading…</p>}
          {list && <Lists list={list} {...actions} />}
        </>
      )}
    </AdminFrame>
  )
}

type Actions = Omit<AuthorsViewProps, 'author' | 'list' | 'error'>

// Runs one action at a time, showing its error. `key` names the button that asked.
function useListAction() {
  const action = useAction<void, { key: string; run: () => Promise<void> }>({ mutationFn: ({ run }) => run() })
  const busy = action.isPending ? action.variables.key : ''
  const error = action.error ? errorMessage(action.error) : ''
  // Whether it worked.
  const run = (key: string, act: () => Promise<void>) =>
    action.mutateAsync({ key, run: act }).then(
      () => true,
      () => false,
    )
  return { busy, error, run }
}

function Lists({ list, onInvite, onRevoke, onRemove, onApprove, onDecline }: Actions & { list: AuthorsList }) {
  const { busy, error, run } = useListAction()
  const [email, setEmail] = useState('')
  const [byline, setByline] = useState('')

  const send = async (event: FormEvent) => {
    event.preventDefault()
    if (await run('invite', () => onInvite(email.trim(), byline.trim()))) {
      setEmail('')
      setByline('')
    }
  }

  return (
    <div className="space-y-8">
      <ErrorText error={error} />
      <section aria-label="Authors" className="space-y-3">
        <h2 className="text-lg font-semibold">Authors</h2>
        <ul className="divide-y divide-line border-y border-line">
          {list.authors.map((a) => (
            <li key={a.user_id} className="flex flex-wrap items-center justify-between gap-3 py-3">
              <span>
                {a.byline}
                <span className="ml-2 text-sm text-muted">
                  {a.is_admin ? 'Admin · ' : ''}
                  {a.recipes} {a.recipes === 1 ? 'Recipe' : 'Recipes'}
                  {a.removed_at ? ' · Removed' : ''}
                </span>
              </span>
              {!a.is_admin && !a.removed_at && (
                <button
                  type="button"
                  className={secondaryButtonClass}
                  disabled={busy !== ''}
                  onClick={() => {
                    if (
                      window.confirm(
                        `Remove ${a.byline}? They can’t sign in to the Kitchen again, and all their Recipes are unpublished and archived.`,
                      )
                    ) {
                      void run(`remove-${a.user_id}`, () => onRemove(a.user_id))
                    }
                  }}
                >
                  Remove
                </button>
              )}
            </li>
          ))}
        </ul>
      </section>

      <section aria-label="Invitations" className="space-y-3">
        <h2 className="text-lg font-semibold">Invitations</h2>
        <form className="flex flex-wrap items-end gap-3" onSubmit={(e) => void send(e)}>
          <label className="block">
            Email
            <input
              className={inputClass}
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </label>
          <label className="block">
            Byline
            <input
              className={inputClass}
              required
              maxLength={60}
              value={byline}
              onChange={(e) => setByline(e.target.value)}
            />
          </label>
          <button className={buttonClass} disabled={busy !== ''}>
            {busy === 'invite' ? 'Inviting…' : 'Invite'}
          </button>
        </form>
        {list.invitations.length === 0 ? (
          <p className="text-muted">No open invitations.</p>
        ) : (
          <ul className="divide-y divide-line border-y border-line">
            {list.invitations.map((i) => (
              <li key={i.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span>
                  {i.byline} <span className="text-sm text-muted">{i.email}</span>
                </span>
                <button
                  type="button"
                  className={secondaryButtonClass}
                  disabled={busy !== ''}
                  onClick={() => void run(`revoke-${i.id}`, () => onRevoke(i.id))}
                >
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section aria-label="Waitlist" className="space-y-3">
        <h2 className="text-lg font-semibold">Waitlist requests</h2>
        {list.waitlist.length === 0 ? (
          <p className="text-muted">No one is waiting.</p>
        ) : (
          <ul className="divide-y divide-line border-y border-line">
            {list.waitlist.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center justify-between gap-3 py-3">
                <span>
                  {r.name} <span className="text-sm text-muted">{r.email}</span>
                </span>
                <span className="flex gap-3">
                  <button
                    type="button"
                    className={secondaryButtonClass}
                    disabled={busy !== ''}
                    onClick={() => void run(`approve-${r.id}`, () => onApprove(r.id))}
                  >
                    Approve
                  </button>
                  <button
                    type="button"
                    className={secondaryButtonClass}
                    disabled={busy !== ''}
                    onClick={() => void run(`decline-${r.id}`, () => onDecline(r.id))}
                  >
                    Decline
                  </button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  )
}
