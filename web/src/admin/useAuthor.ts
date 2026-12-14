import type { SupabaseClient } from '@supabase/supabase-js'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { errorText } from '../api'
import { meQuery } from '../me'
import { queryKeys } from '../queryKeys'
import { errorMessage, signInStep } from './signIn'
import { getSupabase } from './supabase'

export type AuthorState =
  | { kind: 'loading' }
  | { kind: 'signed-in'; supabase: SupabaseClient; email: string | null; byline: string; isAdmin: boolean }
  | { kind: 'refused'; supabase: SupabaseClient; detail: string }
  | { kind: 'error'; message: string }

/** Where the Author's sign-in stands, as an Admin page's view shows it: an AuthorState without
 * the Supabase client. */
export type AuthorStatus =
  | { kind: 'loading' }
  | { kind: 'signed-in'; email: string | null; byline?: string; isAdmin?: boolean }
  | { kind: 'refused'; detail: string }
  | { kind: 'error'; message: string }

// Every Kitchen page starts here (spec §10, §17): an Author (the Admin with password and TOTP,
// any other Author with password), as FastAPI confirms (`/kitchen/me`). Anyone else goes to the sign-in page. Signing out in
// another tab ends this one's session too.
//
// The sign-in sequence (supabase-js's session and two-factor level, signInStep) is checked on
// every page. FastAPI's answer is the shared `['me']` query (me.ts): a page opened again shows the
// Author at once from an answer under half a minute old, and asks again after that. A refusal is
// never reused: the Author may have signed in since, so the page waits for its own answer.
export function useAuthor(): AuthorState {
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const [session, setSession] = useState<SessionState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    let unsubscribe = () => {}

    async function load() {
      const supabase = await getSupabase()
      if (cancelled) return
      const { data } = supabase.auth.onAuthStateChange((event) => {
        if (event === 'SIGNED_OUT') {
          queryClient.removeQueries({ queryKey: queryKeys.me })
          navigate('/kitchen/login', { replace: true })
        }
      })
      unsubscribe = () => data.subscription.unsubscribe()

      if ((await signInStep(supabase)) !== 'done') {
        if (!cancelled) navigate('/kitchen/login', { replace: true })
        return
      }
      if (!cancelled) setSession({ kind: 'ready', supabase })
    }

    load().catch((err: unknown) => {
      if (!cancelled) setSession({ kind: 'error', message: errorMessage(err) })
    })
    return () => {
      cancelled = true
      unsubscribe()
    }
  }, [navigate, queryClient])

  const me = useQuery({
    ...meQuery(),
    enabled: session.kind === 'ready',
    refetchOnMount: (query) => (query.state.data?.status === 200 ? true : 'always'),
  })
  // An answer this page may use: FastAPI's welcome from the cache, or anything it answered since.
  const answer = me.data && (me.data.status === 200 || me.isFetchedAfterMount) ? me.data : undefined

  const unauthorised = session.kind === 'ready' && answer?.status === 401
  useEffect(() => {
    if (unauthorised) navigate('/kitchen/login', { replace: true })
  }, [unauthorised, navigate])

  if (session.kind !== 'ready') return session
  if (me.isError && me.isFetchedAfterMount) return { kind: 'error', message: errorMessage(me.error) }
  if (!answer || answer.status === 401) return { kind: 'loading' }
  const { supabase } = session
  if (answer.me) {
    const { email, byline, is_admin: isAdmin } = answer.me
    return { kind: 'signed-in', supabase, email, byline, isAdmin }
  }
  if (answer.status === 403) {
    const detail = errorText(answer.body, answer.status)
    return { kind: 'refused', supabase, detail: detail === 'HTTP 403' ? 'Not allowed.' : detail }
  }
  return { kind: 'error', message: errorText(answer.body, answer.status) }
}

type SessionState = { kind: 'loading' } | { kind: 'ready'; supabase: SupabaseClient } | { kind: 'error'; message: string }
