import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { useNavigate } from 'react-router'
import { adminFetch } from './adminApi'
import { errorMessage, signInStep } from './signIn'
import { getSupabase } from './supabase'
import { AdminFrame, buttonClass, ErrorText } from './ui'

type State =
  | { kind: 'loading' }
  | { kind: 'signed-in'; email: string | null }
  | { kind: 'refused'; detail: string }
  | { kind: 'error'; message: string }

// `/recipes/admin` (spec §10): only the Author, signed in with password and TOTP. Anyone else
// goes to the sign-in page. The recipe list and Publishing come in later slices.
export function AdminPage() {
  const navigate = useNavigate()
  const [supabase, setSupabase] = useState<SupabaseClient>()
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    let cancelled = false
    let unsubscribe = () => {}

    async function load() {
      const client = await getSupabase()
      if (cancelled) return
      setSupabase(client)
      // Signing out in another tab ends this one's session too.
      const { data } = client.auth.onAuthStateChange((event) => {
        if (event === 'SIGNED_OUT') navigate('/admin/login', { replace: true })
      })
      unsubscribe = () => data.subscription.unsubscribe()

      if ((await signInStep(client)) !== 'done') {
        if (!cancelled) navigate('/admin/login', { replace: true })
        return
      }
      const response = await adminFetch(client, '/me')
      if (cancelled) return
      if (response.status === 401) {
        navigate('/admin/login', { replace: true })
      } else if (response.ok) {
        const me = (await response.json()) as { email: string | null }
        setState({ kind: 'signed-in', email: me.email })
      } else {
        const body = (await response.json().catch(() => ({}))) as { detail?: string }
        if (response.status === 403) {
          setState({ kind: 'refused', detail: body.detail ?? 'Not allowed.' })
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

  const signOut = async () => {
    await supabase?.auth.signOut()
    navigate('/admin/login', { replace: true })
  }

  const signOutButton = (
    <button className={buttonClass} onClick={() => void signOut()}>
      Sign out
    </button>
  )

  return (
    <AdminFrame title="Admin">
      {state.kind === 'loading' && <p className="text-stone-600">Loading…</p>}
      {state.kind === 'signed-in' && (
        <>
          <p>Signed in as {state.email ?? 'the Author'}.</p>
          {signOutButton}
        </>
      )}
      {state.kind === 'refused' && (
        <>
          <ErrorText error={state.detail} />
          {signOutButton}
        </>
      )}
      {state.kind === 'error' && <ErrorText error={state.message} />}
    </AdminFrame>
  )
}
