import type { SupabaseClient } from '@supabase/supabase-js'
import { useState, type FormEvent } from 'react'
import { saveOverrides, type Draft, type Scale, type Scales, type ScaleOverrides } from './drafts'
import { errorMessage } from './signIn'
import { cardButtonClass, cardSecondaryButtonClass } from '../buttons'
import { ErrorText, inputClass } from './ui'

// The Scales step (spec §6): ½×, 1× and 2× as FastAPI computed them, by arithmetic, and the
// Author's per-scale overrides for pan, bake time and oven temperature.
export function ScalesStep({
  scales,
  supabase,
  id,
  onSaved,
}: {
  scales: Scales
  supabase: SupabaseClient
  id: string
  onSaved: (draft: Draft) => void
}) {
  return (
    <section aria-label="Scales" className="space-y-3">
      <h3 className="font-semibold">Scales</h3>
      <p className="text-sm text-stone-600">
        Worked out by arithmetic. Override anything you've actually tested.
      </p>
      <div className="grid gap-3 sm:grid-cols-3">
        {scales.scales.map((scale) => (
          <ScaleCard
            key={scale.factor}
            scale={scale}
            scales={scales}
            supabase={supabase}
            id={id}
            onSaved={onSaved}
          />
        ))}
      </div>
    </section>
  )
}

function isOverridden(scale: Scale): boolean {
  const o = scale.overrides
  return !!o && (o.pan !== null || o.bake_time !== null || o.oven_temperature !== null)
}

function status(scale: Scale): { text: string; className: string } {
  if (!scale.available) return { text: 'Unavailable', className: 'text-red-700' }
  if (scale.untested_warning)
    return { text: 'Pan changes: Readers see “not tested”', className: 'text-amber-800' }
  if (isOverridden(scale)) return { text: 'Your overrides: no warning', className: 'text-green-800' }
  if (scale.factor === 1) return { text: 'As written', className: 'text-stone-600' }
  return { text: 'No warning', className: 'text-stone-600' }
}

function ScaleCard({
  scale,
  scales,
  supabase,
  id,
  onSaved,
}: {
  scale: Scale
  scales: Scales
  supabase: SupabaseClient
  id: string
  onSaved: (draft: Draft) => void
}) {
  const { text, className } = status(scale)
  return (
    <article
      aria-label={`Scale ${scale.label}`}
      className="space-y-2 rounded border border-stone-200 p-3 text-sm"
    >
      <div className="flex items-baseline justify-between gap-2">
        <h4 className="text-base font-semibold">{scale.label}</h4>
        <span className={`text-xs font-semibold ${className}`} data-testid="scale-status">
          {text}
        </span>
      </div>
      {!scale.available && <p className="text-red-700">{scale.reason}</p>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-2">
        {scale.pan && (
          <>
            <dt className="text-stone-600">Pan</dt>
            <dd>{scale.pan}</dd>
          </>
        )}
        <dt className="text-stone-600">Makes</dt>
        <dd>{scale.yield || 'Yield missing'}</dd>
        {scale.bake_time && (
          <>
            <dt className="text-stone-600">Bake</dt>
            <dd>{scale.bake_time}</dd>
          </>
        )}
        {scale.oven_temperature && (
          <>
            <dt className="text-stone-600">Oven</dt>
            <dd>{scale.oven_temperature}</dd>
          </>
        )}
      </dl>
      {scale.opening_note && <p className="italic">{scale.opening_note}</p>}
      <details>
        <summary className="cursor-pointer text-stone-600">Ingredients at {scale.label}</summary>
        {scale.groups.map((group, g) => (
          <div key={g} className="mt-1">
            {group.name && <h5 className="font-medium">{group.name}</h5>}
            <ul className="list-disc pl-5">
              {group.lines.map((line, n) => (
                <li key={n}>
                  {line.amount && <strong>{line.amount}</strong>} {line.item}
                  {line.hint && `: ${line.hint}`}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </details>
      {scale.overrides && (
        <OverridesForm
          // A fresh form whenever the saved overrides change.
          key={JSON.stringify(scale.overrides)}
          scale={scale}
          scales={scales}
          supabase={supabase}
          id={id}
          onSaved={onSaved}
        />
      )}
    </article>
  )
}

const STALE_TEXT = 'What this overrides has changed since you set it. Check it and save again.'

function numberText(value: number | null | undefined): string {
  return value === null || value === undefined ? '' : String(value)
}

function OverridesForm({
  scale,
  scales,
  supabase,
  id,
  onSaved,
}: {
  scale: Scale
  scales: Scales
  supabase: SupabaseClient
  id: string
  onSaved: (draft: Draft) => void
}) {
  const saved = scale.overrides!
  const panIndex = saved.pan
    ? scales.pan_options.findIndex((p) => p.name === saved.pan!.name && p.size === saved.pan!.size)
    : -1
  const [pan, setPan] = useState(panIndex >= 0 ? String(panIndex) : '')
  const [count, setCount] = useState<1 | 2>(saved.pan?.count ?? 1)
  const [bakeMin, setBakeMin] = useState(numberText(saved.bake_time?.min))
  const [bakeMax, setBakeMax] = useState(numberText(saved.bake_time?.max))
  const [oven, setOven] = useState(numberText(saved.oven_temperature))
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const stale = new Set(saved.stale)

  function overrides(): ScaleOverrides | string {
    let bake_time: ScaleOverrides['bake_time'] = null
    if (bakeMin.trim() || bakeMax.trim()) {
      const min = Number(bakeMin || bakeMax)
      const max = Number(bakeMax || bakeMin)
      if (!(min > 0 && max > 0)) return 'Bake time is in minutes, more than 0.'
      if (max < min) return "The longest bake time can't be shorter than the shortest."
      bake_time = { min, max }
    }
    let oven_temperature: number | null = null
    if (oven.trim()) {
      oven_temperature = Number(oven)
      if (!(oven_temperature >= 150 && oven_temperature <= 600))
        return 'Oven temperature is in °F, between 150 and 600.'
    }
    const option = pan === '' ? null : scales.pan_options[Number(pan)]
    return {
      pan: option ? { name: option.name, size: option.size, count } : null,
      bake_time,
      oven_temperature,
    }
  }

  async function save(next: ScaleOverrides) {
    setSaving(true)
    setError('')
    try {
      onSaved(await saveOverrides(supabase, id, scale.factor, next))
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      // Saving the same values again keeps this form (its key is unchanged), so re-enable it.
      setSaving(false)
    }
  }

  function onSubmit(event: FormEvent) {
    event.preventDefault()
    const next = overrides()
    if (typeof next === 'string') setError(next)
    else void save(next)
  }

  return (
    <details open={isOverridden(scale) || undefined}>
      <summary className="cursor-pointer text-stone-600">Override pan, time or temperature</summary>
      <form className="mt-2 space-y-2" onSubmit={onSubmit} aria-label={`Overrides for ${scale.label}`}>
        {!scales.no_pan && (
          <div>
            <label className="block">
              Pan
              <select className={inputClass} value={pan} onChange={(e) => setPan(e.target.value)}>
                <option value="">As computed</option>
                {scales.pan_options.map((p, n) => (
                  <option key={n} value={String(n)}>
                    {p.size ? `${p.name} (${p.size})` : p.name}
                  </option>
                ))}
              </select>
            </label>
            {pan !== '' && (
              <label className="mt-1 block">
                How many
                <select
                  className={inputClass}
                  value={String(count)}
                  onChange={(e) => setCount(e.target.value === '2' ? 2 : 1)}
                >
                  <option value="1">One</option>
                  <option value="2">Two</option>
                </select>
              </label>
            )}
            {stale.has('pan') && <p className="text-amber-800">{STALE_TEXT}</p>}
          </div>
        )}
        <fieldset>
          <legend>Bake time (minutes)</legend>
          <div className="flex items-center gap-2">
            <input
              className={inputClass}
              aria-label="Shortest bake time"
              inputMode="numeric"
              value={bakeMin}
              onChange={(e) => setBakeMin(e.target.value)}
            />
            <span>to</span>
            <input
              className={inputClass}
              aria-label="Longest bake time"
              inputMode="numeric"
              value={bakeMax}
              onChange={(e) => setBakeMax(e.target.value)}
            />
          </div>
          {stale.has('bake_time') && <p className="text-amber-800">{STALE_TEXT}</p>}
        </fieldset>
        <label className="block">
          Oven temperature (°F)
          <input
            className={inputClass}
            inputMode="numeric"
            value={oven}
            onChange={(e) => setOven(e.target.value)}
          />
        </label>
        {stale.has('oven_temperature') && <p className="text-amber-800">{STALE_TEXT}</p>}
        <ErrorText error={error} />
        <div className="space-y-2">
          <button
            type="submit"
            className={cardButtonClass}
            disabled={saving}
          >
            Save overrides
          </button>
          {isOverridden(scale) && (
            <button
              type="button"
              className={cardSecondaryButtonClass}
              disabled={saving}
              onClick={() => void save({ pan: null, bake_time: null, oven_temperature: null })}
            >
              Clear overrides
            </button>
          )}
        </div>
      </form>
    </details>
  )
}
