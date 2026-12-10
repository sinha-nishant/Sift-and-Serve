import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { errorText } from '../api'
import { kitchen } from './adminApi'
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
export function useAuthor(): AuthorState {
  const navigate = useNavigate()
  const [state, setState] = useState<AuthorState>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    let unsubscribe = () => {}

    async function load() {
      const supabase = await getSupabase()
      if (cancelled) return
      const { data } = supabase.auth.onAuthStateChange((event) => {
        if (event === 'SIGNED_OUT') navigate('/kitchen/login', { replace: true })
      })
      unsubscribe = () => data.subscription.unsubscribe()

      if ((await signInStep(supabase)) !== 'done') {
        if (!cancelled) navigate('/kitchen/login', { replace: true })
        return
      }
      const { data: me, error, response } = await kitchen(supabase).GET('/recipes/api/admin/me')
      if (cancelled) return
      if (response.status === 401) {
        navigate('/kitchen/login', { replace: true })
      } else if (me) {
        setState({ kind: 'signed-in', supabase, email: me.email, byline: me.byline, isAdmin: me.is_admin })
      } else if (response.status === 403) {
        const detail = errorText(error, response.status)
        setState({ kind: 'refused', supabase, detail: detail === 'HTTP 403' ? 'Not allowed.' : detail })
      } else {
        setState({ kind: 'error', message: errorText(error, response.status) })
      }
    }

    load().catch((err: unknown) => {
      if (!cancelled) setState({ kind: 'error', message: errorMessage(err) })
    })
    return () => {
      cancelled = true
      unsubscribe()
    }
  }, [navigate])

  return state
}
