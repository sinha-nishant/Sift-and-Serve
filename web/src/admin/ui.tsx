import type { ReactNode } from 'react'
import { AdminHeader } from '../SiteChrome'
import { Noindex } from './Noindex'

// The Admin area's plain page frame. Never linked from Reader pages.
export function AdminFrame({
  title,
  wide = false,
  nav = false,
  children,
}: {
  title: string
  // narrow: sign-in forms; wide: lists; full: a draft beside its progress rail.
  wide?: boolean | 'full'
  // The header's links: off on the sign-in pages, where they would only lead back to sign-in.
  nav?: boolean
  children: ReactNode
}) {
  const width = wide === 'full' ? 'max-w-[1184px]' : wide ? 'max-w-3xl' : 'max-w-sm'
  return (
    <div className="min-h-screen bg-page text-ink">
      <AdminHeader nav={nav} />
      <main className={`mx-auto px-4 py-8 sm:px-6 ${width}`}>
        <Noindex />
        <title>{`${title} · Recipes Admin`}</title>
        <h1 className="font-display text-[32px] leading-tight font-bold tracking-[-0.02em]">{title}</h1>
        <div className="mt-6 space-y-4">{children}</div>
      </main>
    </div>
  )
}

export const inputClass = 'mt-1 block w-full rounded-[10px] border border-line-strong bg-card px-3 py-2'
// Buttons: the site's one style is in ../buttons.ts.

export function ErrorText({ error }: { error: string }) {
  return error ? (
    <p role="alert" className="text-sm text-warn">
      {error}
    </p>
  ) : null
}

// A six-digit code from the authenticator app.
export function CodeField({ value, onChange }: { value: string; onChange: (code: string) => void }) {
  return (
    <label className="block">
      Code from your authenticator app
      <input
        className={inputClass}
        name="code"
        inputMode="numeric"
        autoComplete="one-time-code"
        pattern="[0-9]{6}"
        maxLength={6}
        required
        value={value}
        onChange={(event) => onChange(event.target.value.replace(/\D/g, ''))}
      />
    </label>
  )
}
