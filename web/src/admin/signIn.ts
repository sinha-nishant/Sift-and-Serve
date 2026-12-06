import type { SupabaseClient } from '@supabase/supabase-js'

// Where the Author is in signing in: no session yet, signed in with a password but TOTP still
// to do (`verify`), or not yet set up (`enrol`, on the first sign-in), or done (`aal2`).
export type SignInStep = 'password' | 'enrol' | 'verify' | 'done'

export async function signInStep(supabase: SupabaseClient): Promise<SignInStep> {
  const { data: session } = await supabase.auth.getSession()
  if (!session.session) return 'password'
  const { data, error } = await supabase.auth.mfa.getAuthenticatorAssuranceLevel()
  if (error) throw error
  if (data.currentLevel === 'aal2') return 'done'
  return data.nextLevel === 'aal2' ? 'verify' : 'enrol'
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
