import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Turnstile, type TurnstileHandle } from '../admin/Turnstile'
import { BASE_PATH } from '../basePath'
import { buttonClass } from '../buttons'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'

const API = `${BASE_PATH}/api/join`

export type JoinConfig = { available: boolean; siteKey: string | null }

async function detail(response: Response, fallback: string): Promise<string> {
  const body = (await response.json().catch(() => ({}))) as { detail?: unknown }
  return typeof body.detail === 'string' ? body.detail : fallback
}

// `/recipes/join` (spec §17): ask to become an Author, with an email and the name for the
// Byline. Turnstile checks it; no account is made until the Admin approves it.
export function JoinPage() {
  const [config, setConfig] = useState<JoinConfig | 'loading' | 'failed'>('loading')

  useEffect(() => {
    const controller = new AbortController()
    fetch(API, { signal: controller.signal })
      .then((r) => (r.ok ? (r.json() as Promise<JoinConfig>) : Promise.reject(new Error())))
      .then(setConfig, () => !controller.signal.aborted && setConfig('failed'))
    return () => controller.abort()
  }, [])

  const send = async (email: string, name: string, captchaToken: string) => {
    const response = await fetch(API, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ email, name, captchaToken }),
    })
    if (!response.ok) throw new Error(await detail(response, 'Your request couldn’t be sent. Try again.'))
  }

  return <JoinView config={config} send={send} />
}

export type JoinViewProps = {
  config: JoinConfig | 'loading' | 'failed'
  send: (email: string, name: string, captchaToken: string) => Promise<void>
}

export function JoinView({ config, send }: JoinViewProps) {
  return (
    <div className="flex min-h-screen flex-col bg-page text-ink">
      <SiteHeader />
      <main className="mx-auto w-full max-w-xl flex-1 space-y-6 px-4 pt-10 pb-20 sm:px-6 sm:pt-14">
        <h1 className="font-display text-[28px] leading-[1.08] font-bold tracking-[-0.02em] sm:text-[40px]">
          Publish your own recipes
        </h1>
        <p className="text-muted">
          Authors are invited. Ask here, and if there’s room you’ll get an email to set up your account.
        </p>
        {config === 'loading' && <p className="text-muted">Loading…</p>}
        {config === 'failed' && <p role="alert">This page couldn’t be loaded. Refresh to try again.</p>}
        {typeof config === 'object' && (!config.available || !config.siteKey) && (
          <p>Requests aren’t open right now. Try again another day.</p>
        )}
        {typeof config === 'object' && config.available && config.siteKey && (
          <JoinForm siteKey={config.siteKey} send={send} />
        )}
      </main>
      <SiteFooter
        link={
          <Link to="/" className={footerLinkClass}>
            All recipes
          </Link>
        }
      />
    </div>
  )
}

const fieldClass = 'mt-1 block w-full rounded-xl border border-line bg-card px-3 py-2'

function JoinForm({ siteKey, send }: { siteKey: string; send: JoinViewProps['send'] }) {
  const [email, setEmail] = useState('')
  const [name, setName] = useState('')
  const [token, setToken] = useState<string>()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [sent, setSent] = useState(false)
  const turnstile = useRef<TurnstileHandle>(null)

  if (sent) return <p role="status">Thanks. Your request is in; you’ll hear by email if it’s approved.</p>

  const submit = async (event: FormEvent) => {
    event.preventDefault()
    if (!token) return
    setBusy(true)
    setError('')
    try {
      await send(email.trim(), name.trim(), token)
      setSent(true)
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err))
      turnstile.current?.reset()
    } finally {
      setBusy(false)
    }
  }

  return (
    <form className="space-y-4" onSubmit={(e) => void submit(e)}>
      <label className="block">
        Email
        <input className={fieldClass} type="email" required maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="block">
        Your name, as it appears on your recipes
        <input className={fieldClass} required maxLength={60} value={name} onChange={(e) => setName(e.target.value)} />
      </label>
      <Turnstile ref={turnstile} siteKey={siteKey} onToken={setToken} />
      {error && <p role="alert">{error}</p>}
      <button className={buttonClass} disabled={busy || !token}>
        {busy ? 'Sending…' : 'Ask to join'}
      </button>
    </form>
  )
}
