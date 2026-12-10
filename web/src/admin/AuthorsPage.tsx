import type { SupabaseClient } from '@supabase/supabase-js'
import { useCallback, useEffect, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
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

// `/recipes/kitchen/authors` (spec §17): the Admin's Authors, Invitations and Waitlist requests.
export function AuthorsPage() {
  const author = useAuthor()
  const supabase = author.kind === 'signed-in' && author.isAdmin ? author.supabase : undefined
  const [list, setList] = useState<AuthorsList>()
  const [error, setError] = useState('')

  const reload = useCallback(async (client: SupabaseClient) => {
    try {
      setList(await fetchAuthors(client))
      setError('')
    } catch (err) {
      setError(errorMessage(err))
    }
  }, [])

  useEffect(() => {
    if (supabase) void reload(supabase)
  }, [supabase, reload])

  // Each action, then the page as it now is.
  const act = (action: (client: SupabaseClient) => Promise<void>) => async () => {
    if (!supabase) throw new Error('Sign in again first.')
    await action(supabase)
    await reload(supabase)
  }

  return (
    <AuthorsView
      author={author}
      list={list}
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
    <AdminFrame title="Authors" wide nav admin={author.kind === 'signed-in' && author.isAdmin === true}>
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

// Runs one action at a time, showing its error.
function useAction() {
  const [busy, setBusy] = useState('')
  const [error, setError] = useState('')
  const run = async (key: string, action: () => Promise<void>) => {
    setBusy(key)
    setError('')
    try {
      await action()
      return true
    } catch (err) {
      setError(errorMessage(err))
      return false
    } finally {
      setBusy('')
    }
  }
  return { busy, error, run }
}

function Lists({ list, onInvite, onRevoke, onRemove, onApprove, onDecline }: Actions & { list: AuthorsList }) {
  const { busy, error, run } = useAction()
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
                  {a.recipes} {a.recipes === 1 ? 'recipe' : 'recipes'}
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
