import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { adminFetch } from './adminApi'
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
      const response = await adminFetch(supabase, '/me')
      if (cancelled) return
      if (response.status === 401) {
        navigate('/kitchen/login', { replace: true })
      } else if (response.ok) {
        const me = (await response.json()) as { email: string | null; byline: string; is_admin: boolean }
        setState({ kind: 'signed-in', supabase, email: me.email, byline: me.byline, isAdmin: me.is_admin })
      } else {
        const body = (await response.json().catch(() => ({}))) as { detail?: string }
        if (response.status === 403) {
          setState({ kind: 'refused', supabase, detail: body.detail ?? 'Not allowed.' })
        } else {
          setState({ kind: 'error', message: body.detail ?? `HTTP ${response.status}` })
        }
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
