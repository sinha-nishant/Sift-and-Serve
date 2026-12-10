import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState, type FormEvent } from 'react'
import { Link, useNavigate } from 'react-router'
import { errorMessage, signInStep, verifyTotp } from './signIn'
import { getSupabase } from './supabase'
import { buttonClass } from '../buttons'
import { AdminFrame, CodeField, ErrorText } from './ui'
import { inputClass } from '../surfaces'

async function sessionStep(client: SupabaseClient): Promise<'password' | 'new-password'> {
  const { data } = await client.auth.getSession()
  return data.session ? 'new-password' : 'password'
}

export type ResetStep = 'loading' | 'expired' | 'verify' | 'new-password'

// `/recipes/kitchen/reset-password`: where Supabase's password-reset email lands (spec §10).
// supabase-js signs in from the link's tokens on load. With two-factor sign-in on, Supabase
// only changes the password of an `aal2` session, so the TOTP code comes first.
export function ResetPasswordPage() {
  return <SetPasswordPage welcome={false} />
}

// `/recipes/kitchen/welcome`: where an Invitation's email lands (spec §17). The same as a reset:
// the link signs the new Author in, and they choose a password.
export function WelcomePage() {
  return <SetPasswordPage welcome />
}

function SetPasswordPage({ welcome }: { welcome: boolean }) {
  const navigate = useNavigate()
  const [supabase, setSupabase] = useState<SupabaseClient>()
  const [step, setStep] = useState<ResetStep>('loading')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [code, setCode] = useState('')
  const [password, setPassword] = useState('')

  useEffect(() => {
    let cancelled = false
    // Read before supabase-js clears it: an expired or used link says so here.
    const linkError = new URLSearchParams(window.location.hash.slice(1)).get('error_description')
    getSupabase()
      .then(async (client) => {
        // An Invitation's link: FastAPI isn't asked anything until the password is saved, because
        // the first request accepts the Invitation (spec §17: once a password is set).
        const next = welcome ? await sessionStep(client) : await signInStep(client)
        if (cancelled) return
        setSupabase(client)
        if (linkError || next === 'password') setStep('expired')
        else if (next === 'verify') setStep('verify')
        else setStep('new-password')
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [welcome])

  async function run(action: (client: SupabaseClient) => Promise<void>) {
    if (!supabase) return
    setBusy(true)
    setError('')
    try {
      await action(supabase)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setBusy(false)
    }
  }

  const verify = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      await verifyTotp(client, code)
      setStep('new-password')
    })
  }

  const savePassword = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      const { error } = await client.auth.updateUser({ password })
      if (error) throw error
      // Signed in; the Admin page sends the Author to set up TOTP if it isn't yet.
      navigate('/kitchen', { replace: true })
    })
  }

  return (
    <ResetPasswordView
      welcome={welcome}
      step={step}
      error={error}
      busy={busy}
      code={code}
      password={password}
      onCodeChange={setCode}
      onPasswordChange={setPassword}
      onVerify={verify}
      onSavePassword={savePassword}
    />
  )
}

export type ResetPasswordViewProps = {
  /** An Invitation's welcome rather than a password reset. */
  welcome?: boolean
  step: ResetStep
  error: string
  busy: boolean
  code: string
  password: string
  onCodeChange: (code: string) => void
  onPasswordChange: (password: string) => void
  onVerify: (event: FormEvent) => void
  onSavePassword: (event: FormEvent) => void
}

/** Where a password-reset email lands: the authenticator code first, then the new password. */
export function ResetPasswordView({
  welcome = false,
  step,
  error,
  busy,
  code,
  password,
  onCodeChange,
  onPasswordChange,
  onVerify,
  onSavePassword,
}: ResetPasswordViewProps) {
  return (
    <AdminFrame title={welcome ? 'Welcome to the Kitchen' : 'Reset your password'}>
      <ErrorText error={error} />
      {step === 'loading' && !error && <p className="text-muted">Loading…</p>}

      {step === 'expired' && (
        <p>
          {welcome ? 'This invitation link has expired or was already used. Ask for a new one.' : 'This reset link has expired or was already used.'}{' '}
          <Link to="/kitchen/login" className="underline">
            Back to sign-in
          </Link>
        </p>
      )}

      {step === 'verify' && (
        <form className="space-y-4" onSubmit={onVerify}>
          <p>First, enter the code from your authenticator app.</p>
          <CodeField value={code} onChange={onCodeChange} />
          <button className={buttonClass} disabled={busy}>
            Verify
          </button>
        </form>
      )}

      {step === 'new-password' && (
        <form className="space-y-4" onSubmit={onSavePassword}>
          {welcome && <p>Choose a password. You’ll sign in with your email and this password.</p>}
          <label className="block">
            {welcome ? 'Password' : 'New password'}
            <input
              className={inputClass}
              type="password"
              name="new-password"
              autoComplete="new-password"
              required
              minLength={8}
              value={password}
              onChange={(event) => onPasswordChange(event.target.value)}
            />
          </label>
          <button className={buttonClass} disabled={busy}>
            Save password
          </button>
        </form>
      )}
    </AdminFrame>
  )
}
