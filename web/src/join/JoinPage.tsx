import { useQuery } from '@tanstack/react-query'
import { useRef, useState, type FormEvent } from 'react'
import { Link } from 'react-router'
import { Turnstile, type TurnstileHandle } from '../admin/Turnstile'
import { api, errorField, type Schemas } from '../api'
import { buttonClass } from '../buttons'
import { queryKeys } from '../queryKeys'
import { useAction } from '../useAction'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'

export type JoinConfig = Schemas['JoinConfig']

// `/recipes/join` (spec §17): ask to become an Author, with an email and the name for the
// Byline. Turnstile checks it; no account is made until the Admin approves it.
export function JoinPage() {
  const query = useQuery({
    queryKey: queryKeys.joinConfig,
    queryFn: async ({ signal }) => {
      const { data } = await api.GET('/recipes/api/join', { signal })
      if (!data) throw new Error('The join settings couldn’t be loaded.')
      return data
    },
  })
  const config: JoinViewProps['config'] = query.data ?? (query.isError ? 'failed' : 'loading')

  const send = async (email: string, name: string, captchaToken: string) => {
    const { error, response } = await api.POST('/recipes/api/join', { body: { email, name, captchaToken } })
    if (!response.ok) {
      const detail = errorField(error, 'detail')
      throw new Error(typeof detail === 'string' ? detail : 'Your request couldn’t be sent. Try again.')
    }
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
        <h1 className="font-display text-display-md leading-[1.08] font-bold tracking-[-0.02em]">
          Publish your own Recipes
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
            All Recipes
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
  const turnstile = useRef<TurnstileHandle>(null)
  const asking = useAction({
    mutationFn: (ask: { email: string; name: string; token: string }) => send(ask.email, ask.name, ask.token),
    // Each token is good for one request.
    onError: () => turnstile.current?.reset(),
  })
  const busy = asking.isPending
  const error = asking.error ? asking.error.message : ''

  if (asking.isSuccess) return <p role="status">Thanks. Your request is in; you’ll hear by email if it’s approved.</p>

  const submit = (event: FormEvent) => {
    event.preventDefault()
    if (!token) return
    asking.mutate({ email: email.trim(), name: name.trim(), token })
  }

  return (
    <form className="space-y-4" onSubmit={submit}>
      <label className="block">
        Email
        <input className={fieldClass} type="email" required maxLength={320} value={email} onChange={(e) => setEmail(e.target.value)} />
      </label>
      <label className="block">
        Your name, as it appears on your Recipes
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
