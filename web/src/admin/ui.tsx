import type { ReactNode } from 'react'
import { Noindex } from './Noindex'

// The Admin area's plain page frame. Never linked from Reader pages.
export function AdminFrame({
  title,
  wide = false,
  children,
}: {
  title: string
  wide?: boolean
  children: ReactNode
}) {
  return (
    <main className={`mx-auto p-6 ${wide ? 'max-w-3xl' : 'max-w-sm'}`}>
      <Noindex />
      <title>{`${title} · Recipes Admin`}</title>
      <h1 className="text-2xl font-semibold">{title}</h1>
      <div className="mt-6 space-y-4">{children}</div>
    </main>
  )
}

export const inputClass = 'mt-1 block w-full rounded border border-stone-300 px-3 py-2'
export const buttonClass =
  'rounded bg-stone-900 px-4 py-2 text-white disabled:cursor-not-allowed disabled:opacity-50'
export const linkButtonClass = 'text-sm text-stone-600 underline'

export function ErrorText({ error }: { error: string }) {
  return error ? (
    <p role="alert" className="text-sm text-red-700">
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
