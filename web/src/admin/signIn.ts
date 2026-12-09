import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'

// Where the Author is in signing in: no session yet, signed in with a password but TOTP still
// to do (`verify`), or not yet set up (`enrol`, the Admin's first sign-in), or done.
export type SignInStep = 'password' | 'enrol' | 'verify' | 'done'

// FastAPI's refusal of the Admin at `aal1` (auth.py `require_author`).
export const NEEDS_TOTP = 'Finish signing in with your two-factor code.'

// Spec §17: the Admin signs in with password and TOTP; any other Author with a password alone.
// Without a TOTP factor, FastAPI says which (`/me`): a refusal that asks for the two-factor code
// means the Admin, who sets one up; anything else is for the Kitchen page to show.
export async function signInStep(supabase: SupabaseClient): Promise<SignInStep> {
  const { data: session } = await supabase.auth.getSession()
  if (!session.session) return 'password'
  const { data, error } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel()
  if (error) throw error
  if (data.currentLevel === 'aal2') return 'done'
  if (data.nextLevel === 'aal2') return 'verify'
  const response = await adminFetch(supabase, '/me')
  // The session's token isn't accepted: sign in again.
  if (response.status === 401) return 'password'
  if (response.status !== 403) return 'done'
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  return body.detail === NEEDS_TOTP ? 'enrol' : 'done'
}

// Checks a code from the Author's authenticator app against their verified TOTP factor. On
// success supabase-js swaps the session for an `aal2` one.
export async function verifyTotp(supabase: SupabaseClient, code: string): Promise<void> {
  const factors = await supabase.auth.mfa.listFactors()
  if (factors.error) throw factors.error
  const factor = factors.data.totp[0]
  if (!factor) throw new Error('No authenticator app is set up for this account.')
  const { error } = await supabase.auth.mfa.challengeAndVerify({ factorId: factor.id, code })
  if (error) throw error
}

// supabase-js errors are Errors with a readable message; anything else is shown as best we can.
export function errorMessage(error: unknown): string {
  if (typeof error === 'object' && error !== null && 'message' in error) {
    return String(error.message)
  }
  return String(error)
}
