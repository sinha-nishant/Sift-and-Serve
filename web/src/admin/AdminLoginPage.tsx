import type { SupabaseClient } from '@supabase/supabase-js'
import { useCallback, useEffect, useRef, useState, type FormEvent, type ReactNode } from 'react'
import { Link, useNavigate } from 'react-router'
import { BASE_PATH } from '../basePath'
import { errorMessage, signInStep, verifyTotp } from './signIn'
import { getSupabase, getTurnstileSiteKey } from './supabase'
import { Turnstile, type TurnstileHandle } from './Turnstile'
import { buttonClass, secondaryButtonClass } from '../buttons'
import { AdminFrame, CodeField, ErrorText } from './ui'
import { inputClass } from '../surfaces'

export type LoginStep = 'loading' | 'password' | 'enrol' | 'verify' | 'forgot' | 'forgot-sent'

export type Enrolment = { factorId: string; qrCode: string; secret: string }

// `/recipes/kitchen/login` (spec §10): email and password, then a TOTP code. On the first
// sign-in, the Author sets up an authenticator app from a QR code instead. There is no sign-up.
// Where the server gives a Turnstile site key, the password and forgot-password forms also need
// a CAPTCHA token for Supabase Auth; the TOTP steps don't (Supabase checks CAPTCHA only on
// password sign-in, sign-up, recovery and OTP requests, not on MFA). Below the password form,
// "Request an account" links to `/recipes/join` for anyone without one.
export function AdminLoginPage() {
  const navigate = useNavigate()
  const [supabase, setSupabase] = useState<SupabaseClient>()
  const [step, setStep] = useState<LoginStep>('loading')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [code, setCode] = useState('')
  const [enrolment, setEnrolment] = useState<Enrolment>()
  const [siteKey, setSiteKey] = useState<string>()
  const [captchaToken, setCaptchaToken] = useState<string>()
  const captcha = useRef<TurnstileHandle>(null)
  // With no site key, nothing waits for a token and none is sent.
  const needsCaptcha = siteKey !== undefined && !captchaToken

  const goToNextStep = useCallback(
    async (client: SupabaseClient) => {
      const next = await signInStep(client)
      if (next === 'done') navigate('/kitchen', { replace: true })
      else setStep(next)
    },
    [navigate],
  )

  // Picks up where the Author left off: signed out, TOTP still to do, or already signed in.
  useEffect(() => {
    let cancelled = false
    getSupabase()
      .then(async (client) => {
        const turnstileSiteKey = await getTurnstileSiteKey()
        if (cancelled) return
        setSiteKey(turnstileSiteKey)
        setSupabase(client)
        await goToNextStep(client)
      })
      .catch((err: unknown) => {
        if (!cancelled) setError(errorMessage(err))
      })
    return () => {
      cancelled = true
    }
  }, [goToNextStep])

  // Runs one action with the busy flag and error message handled.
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

  const signIn = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      // A token is good for one attempt, so the widget starts over whatever the outcome.
      const token = captchaToken
      captcha.current?.reset()
      const { error } = await client.auth.signInWithPassword({
        email,
        password,
        ...(token && { options: { captchaToken: token } }),
      })
      if (error) throw error
      setPassword('')
      await goToNextStep(client)
    })
  }

  const verify = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      await verifyTotp(client, code)
      navigate('/kitchen', { replace: true })
    })
  }

  const startEnrolment = () =>
    run(async (client) => {
      // An earlier, unfinished set-up leaves an unverified factor: remove it and start again.
      const factors = await client.auth.mfa.listFactors()
      if (factors.error) throw factors.error
      for (const factor of factors.data.all) {
        if (factor.factor_type === 'totp' && factor.status === 'unverified') {
          const { error } = await client.auth.mfa.unenroll({ factorId: factor.id })
          if (error) throw error
        }
      }
      const { data, error } = await client.auth.mfa.enroll({
        factorType: 'totp',
        friendlyName: 'Sift & Serve',
      })
      if (error) throw error
      setEnrolment({ factorId: data.id, qrCode: data.totp.qr_code, secret: data.totp.secret })
    })

  const finishEnrolment = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      if (!enrolment) return
      const { error } = await client.auth.mfa.challengeAndVerify({
        factorId: enrolment.factorId,
        code,
      })
      if (error) throw error
      navigate('/kitchen', { replace: true })
    })
  }

  const startOver = () =>
    run(async (client) => {
      await client.auth.signOut()
      setEnrolment(undefined)
      setCode('')
      setStep('password')
    })

  const sendResetEmail = (event: FormEvent) => {
    event.preventDefault()
    void run(async (client) => {
      const token = captchaToken
      captcha.current?.reset()
      const { error } = await client.auth.resetPasswordForEmail(email, {
        redirectTo: `${window.location.origin}${BASE_PATH}/kitchen/reset-password`,
        ...(token && { captchaToken: token }),
      })
      if (error) throw error
      setStep('forgot-sent')
    })
  }

  return (
    <AdminLoginView
      step={step}
      error={error}
      busy={busy}
      email={email}
      password={password}
      code={code}
      enrolment={enrolment}
      needsCaptcha={needsCaptcha}
      captcha={siteKey && <Turnstile ref={captcha} siteKey={siteKey} onToken={setCaptchaToken} />}
      onEmailChange={setEmail}
      onPasswordChange={setPassword}
      onCodeChange={setCode}
      onSignIn={signIn}
      onVerify={verify}
      onStartEnrolment={() => void startEnrolment()}
      onFinishEnrolment={finishEnrolment}
      onStartOver={() => void startOver()}
      onForgot={() => {
        setError('')
        setStep('forgot')
      }}
      onBackToSignIn={() => setStep('password')}
      onSendResetEmail={sendResetEmail}
    />
  )
}

export type AdminLoginViewProps = {
  step: LoginStep
  error: string
  busy: boolean
  email: string
  password: string
  code: string
  /** The authenticator set-up under way: its QR code and key. */
  enrolment?: Enrolment
  /** A CAPTCHA token is still needed before the password or reset form can send. */
  needsCaptcha: boolean
  /** The CAPTCHA widget (Turnstile), where the server asks for one. */
  captcha?: ReactNode
  onEmailChange: (email: string) => void
  onPasswordChange: (password: string) => void
  onCodeChange: (code: string) => void
  onSignIn: (event: FormEvent) => void
  onVerify: (event: FormEvent) => void
  onStartEnrolment: () => void
  onFinishEnrolment: (event: FormEvent) => void
  onStartOver: () => void
  onForgot: () => void
  onBackToSignIn: () => void
  onSendResetEmail: (event: FormEvent) => void
}

/** The Author's sign-in: email and password, then an authenticator code (or setting one up the
 * first time), and the forgot-password form. */
export function AdminLoginView(props: AdminLoginViewProps) {
  const { step, error, busy, email, password, code, enrolment, needsCaptcha, captcha } = props
  const cancel = (
    <button type="button" className={secondaryButtonClass} onClick={props.onStartOver}>
      Cancel and sign out
    </button>
  )

  return (
    <AdminFrame title="Sign in">
      <ErrorText error={error} />

      {step === 'loading' && !error && <p className="text-muted">Loading…</p>}

      {step === 'password' && (
        <form className="space-y-4" onSubmit={props.onSignIn}>
          <label className="block">
            Email
            <input
              className={inputClass}
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => props.onEmailChange(event.target.value)}
            />
          </label>
          <label className="block">
            Password
            <input
              className={inputClass}
              type="password"
              name="password"
              autoComplete="current-password"
              required
              value={password}
              onChange={(event) => props.onPasswordChange(event.target.value)}
            />
          </label>
          {captcha}
          <div className="flex flex-wrap gap-3">
            <button className={buttonClass} disabled={busy || needsCaptcha}>
              Sign in
            </button>
            <button type="button" className={secondaryButtonClass} onClick={props.onForgot}>
              Forgot your password?
            </button>
          </div>
        </form>
      )}

      {step === 'password' && (
        <div className="space-y-3 border-t border-line pt-6">
          <p className="text-muted">Don’t have an account?</p>
          <Link to="/join" className={secondaryButtonClass}>
            Request an account
          </Link>
        </div>
      )}

      {step === 'verify' && (
        <form className="space-y-4" onSubmit={props.onVerify}>
          <CodeField value={code} onChange={props.onCodeChange} />
          <div className="flex flex-wrap gap-3">
            <button className={buttonClass} disabled={busy}>
              Verify
            </button>
            {cancel}
          </div>
        </form>
      )}

      {step === 'enrol' && !enrolment && (
        <div className="space-y-4">
          <p>Your account needs two-factor sign-in. Set up an authenticator app to continue.</p>
          <div className="flex flex-wrap gap-3">
            <button className={buttonClass} disabled={busy} onClick={props.onStartEnrolment}>
              Set up authenticator app
            </button>
            {cancel}
          </div>
        </div>
      )}

      {step === 'enrol' && enrolment && (
        <form className="space-y-4" onSubmit={props.onFinishEnrolment}>
          <p>Scan this QR code with your authenticator app, then enter the code it shows.</p>
          <img src={enrolment.qrCode} alt="QR code for your authenticator app" className="size-48" />
          <p className="text-sm text-muted">
            Can't scan it? Enter this key instead:{' '}
            <code className="break-all">{enrolment.secret}</code>
          </p>
          <CodeField value={code} onChange={props.onCodeChange} />
          <div className="flex flex-wrap gap-3">
            <button className={buttonClass} disabled={busy}>
              Turn on two-factor sign-in
            </button>
            {cancel}
          </div>
        </form>
      )}

      {step === 'forgot' && (
        <form className="space-y-4" onSubmit={props.onSendResetEmail}>
          <label className="block">
            Email
            <input
              className={inputClass}
              type="email"
              name="email"
              autoComplete="username"
              required
              value={email}
              onChange={(event) => props.onEmailChange(event.target.value)}
            />
          </label>
          {captcha}
          <div className="flex flex-wrap gap-3">
            <button className={buttonClass} disabled={busy || needsCaptcha}>
              Email me a reset link
            </button>
            <button type="button" className={secondaryButtonClass} onClick={props.onBackToSignIn}>
              Back to sign-in
            </button>
          </div>
        </form>
      )}

      {step === 'forgot-sent' && (
        <p>If that address has an account, a reset link is on its way. It opens this site.</p>
      )}
    </AdminFrame>
  )
}
