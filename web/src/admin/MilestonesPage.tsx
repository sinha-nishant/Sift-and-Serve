import { panelClass } from '../surfaces'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { Link, useNavigate, useParams } from 'react-router'
import { CHIP_COLOURS } from './chipColours'
import { splitReferences, type Reference, type Revision, type Scale } from './drafts'
import {
  fetchMilestone,
  fetchMilestones,
  milestoneDate,
  REPLACES_PENDING,
  restoreMilestone,
  type Milestone,
  type MilestoneList,
} from './milestones'
import { errorMessage } from './signIn'
import { cardButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor } from './useAuthor'

// Milestones (spec §7): a Recipe's history, one saved copy per Publish that changed it. The
// Author views one in full and can restore it as pending changes; a restore never goes live by
// itself, and publishing the restored changes saves a new Milestone.

function useSupabase(): { supabase?: SupabaseClient; problem?: string; loading: boolean; admin?: boolean } {
  const author = useAuthor()
  if (author.kind === 'signed-in') return { supabase: author.supabase, loading: false, admin: author.isAdmin }
  if (author.kind === 'refused') return { problem: author.detail, loading: false }
  if (author.kind === 'error') return { problem: author.message, loading: false }
  return { loading: true }
}

// `/recipes/kitchen/recipes/<id>/milestones`: the list, newest first, with number and date.
export function MilestonesPage() {
  const { id = '' } = useParams()
  const { supabase, problem, loading, admin } = useSupabase()
  const [list, setList] = useState<MilestoneList>()
  const [error, setError] = useState('')

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    fetchMilestones(supabase, id).then(
      (found) => !cancelled && setList(found),
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    return () => {
      cancelled = true
    }
  }, [supabase, id])

  return (
    <MilestonesView
      id={id}
      admin={admin}
      loading={loading || (!!supabase && !list && !error)}
      error={problem ?? error}
      list={list}
    />
  )
}

export type MilestonesViewProps = {
  /** The Recipe's id, for its links. */
  id: string
  loading: boolean
  error: string
  list?: MilestoneList
  /** The Admin's header also links to Categories. */
  admin?: boolean
}

/** A Recipe's Milestones, newest first, with number and date. */
export function MilestonesView({ id, loading, error, list, admin }: MilestonesViewProps) {
  return (
    <AdminFrame title="Milestones" wide nav admin={admin}>
      {loading && <p className="text-muted">Loading…</p>}
      <ErrorText error={error} />
      {list && (
        <>
          <p>
            <Link className="underline" to={`/kitchen/recipes/${id}`}>
              {list.recipe.title}
            </Link>
          </p>
          {list.milestones.length === 0 ? (
            <p className="text-muted">No Milestones yet: one is saved at each Publish that changes the Recipe.</p>
          ) : (
            <ol aria-label="Milestones" className="divide-y divide-line rounded-2xl border border-line bg-card">
              {list.milestones.map((m) => (
                <li key={m.number} className="flex flex-wrap items-baseline gap-3 p-3">
                  <Link className="font-semibold underline" to={`/kitchen/recipes/${id}/milestones/${m.number}`}>
                    Milestone {m.number}
                  </Link>
                  <span className="text-sm text-muted">{milestoneDate(m.published_at)}</span>
                  <span className="text-sm">{m.title}</span>
                  {m.by_the_admin && <span className="text-sm text-muted">Published by the Admin</span>}
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </AdminFrame>
  )
}

// `/recipes/kitchen/recipes/<id>/milestones/<number>`: one Milestone in full, with Restore.
export function MilestonePage() {
  const { id = '', number = '' } = useParams()
  const { supabase, problem, loading, admin } = useSupabase()
  const navigate = useNavigate()
  const [milestone, setMilestone] = useState<Milestone>()
  // Undefined while the list loads, null if it failed.
  const [recipe, setRecipe] = useState<MilestoneList['recipe'] | null>()
  const [error, setError] = useState('')
  const [restoring, setRestoring] = useState(false)

  useEffect(() => {
    if (!supabase) return
    let cancelled = false
    fetchMilestone(supabase, id, number).then(
      (found) => !cancelled && setMilestone(found),
      (err: unknown) => !cancelled && setError(errorMessage(err)),
    )
    // Only for the state and whether changes are pending; if it fails, Restore asks anyway.
    fetchMilestones(supabase, id).then(
      (list) => !cancelled && setRecipe(list.recipe),
      () => !cancelled && setRecipe(null),
    )
    return () => {
      cancelled = true
    }
  }, [supabase, id, number])

  // Unknown (the list didn't load) counts as pending: better a needless warning than lost edits.
  const pending = recipe?.pending_changes ?? true

  async function restore() {
    if (!supabase) return
    if (pending && !window.confirm(`${REPLACES_PENDING} Restore this Milestone?`)) return
    setRestoring(true)
    setError('')
    try {
      await restoreMilestone(supabase, id, number, pending)
      navigate(`/kitchen/recipes/${id}`)
    } catch (err) {
      const message = errorMessage(err)
      // Pending changes were made meanwhile: say so, and the next Restore warns first.
      if (message === REPLACES_PENDING && recipe) setRecipe({ ...recipe, pending_changes: true })
      setError(message === REPLACES_PENDING ? 'You have pending changes now. Restore again to replace them.' : message)
      setRestoring(false)
    }
  }

  return (
    <MilestoneView
      id={id}
      admin={admin}
      number={number}
      loading={loading || (!!supabase && !milestone && !error)}
      problem={problem ?? ''}
      milestone={milestone}
      recipe={recipe}
      error={error}
      restoring={restoring}
      onRestore={() => void restore()}
    />
  )
}

export type MilestoneViewProps = {
  /** The Recipe's id, for its links. */
  id: string
  number: string
  loading: boolean
  /** Why the Author can't see it (sign-in). */
  problem: string
  milestone?: Milestone
  /** The Recipe's state and pending changes: undefined while loading, null if that failed. */
  recipe?: MilestoneList['recipe'] | null
  error: string
  restoring: boolean
  onRestore: () => void
  /** The Admin's header also links to Categories. */
  admin?: boolean
}

/** One Milestone in full, with Restore as pending changes. */
export function MilestoneView({
  id,
  number,
  loading,
  problem,
  milestone,
  recipe,
  error,
  restoring,
  onRestore,
  admin,
}: MilestoneViewProps) {
  const restorable = recipe == null || recipe.state === 'published' || recipe.state === 'unpublished'
  return (
    <AdminFrame title={`Milestone ${number}`} wide nav admin={admin}>
      {loading && <p className="text-muted">Loading…</p>}
      <ErrorText error={problem} />
      <p>
        <Link className="underline" to={`/kitchen/recipes/${id}/milestones`}>
          All Milestones
        </Link>
      </p>
      {milestone && (
        <>
          <section aria-label="Restore" className={`space-y-2 ${panelClass} text-sm`}>
            <p>
              Published {milestoneDate(milestone.milestone.published_at)}. Restoring makes this the
              Recipe’s pending changes for you to review; Readers see nothing new until you choose
              “Publish changes”.
              {recipe?.pending_changes && ` ${REPLACES_PENDING}`}
            </p>
            {restorable ? (
              <button type="button" className={cardButtonClass} disabled={restoring || recipe === undefined} onClick={onRestore}>
                {restoring ? 'Restoring…' : 'Restore as pending changes'}
              </button>
            ) : (
              <p className="text-muted">Only a published or unpublished Recipe can restore a Milestone.</p>
            )}
          </section>
          <MilestoneContent milestone={milestone} />
        </>
      )}
      <ErrorText error={error} />
    </AdminFrame>
  )
}

function RefText({ text, references }: { text: string; references: Record<string, Reference> }) {
  return (
    <>
      {splitReferences(text, references).map((piece, n) =>
        typeof piece === 'string' ? (
          <span key={n}>{piece}</span>
        ) : (
          <span key={n} className={`rounded px-1 ${CHIP_COLOURS[piece.reference.kind] ?? ''}`}>
            {piece.reference.label}
          </span>
        ),
      )}
    </>
  )
}

function Steps({ method, references }: { method: Revision['method']; references: Record<string, Reference> }) {
  return (
    <ol className="list-decimal space-y-2 pl-5">
      {method.map((step) => (
        <li key={step.number}>
          <RefText text={step.text} references={references} />
          {step.substeps.length > 0 && (
            <ol className="mt-1 list-[lower-alpha] space-y-1 pl-5">
              {step.substeps.map((sub, n) => (
                <li key={n}>
                  <RefText text={sub} references={references} />
                </li>
              ))}
            </ol>
          )}
        </li>
      ))}
    </ol>
  )
}

const LEVELS = [
  ['hobbyist', 'Hobbyist'],
  ['beginner', 'Beginner'],
  ['expert', 'Expert'],
] as const

function MilestoneContent({ milestone }: { milestone: Milestone }) {
  const copy = milestone.content
  return (
    <article className="space-y-6">
      {milestone.photo && (
        <img src={milestone.photo.large} alt={copy.title} className="w-full rounded" />
      )}
      <section aria-label="Recipe" className="space-y-2">
        <h2 className="text-xl font-semibold">{copy.title}</h2>
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
          <dt className="text-muted">Category</dt>
          <dd>{copy.category.name}</dd>
          <dt className="text-muted">Yield</dt>
          <dd>{copy.yield}</dd>
          {copy.times.total.text && <FragmentRow label="Total time" value={copy.times.total.text} />}
          {copy.times.active.text && <FragmentRow label="Active time" value={copy.times.active.text} />}
        </dl>
        {copy.headnote && <p className="whitespace-pre-line">{copy.headnote}</p>}
      </section>
      <section aria-label="Equipment" className="space-y-1">
        <h3 className="font-semibold">Equipment</h3>
        {copy.no_pan && <p className="text-sm">No pan</p>}
        <ul className="list-disc pl-5 text-sm">
          {copy.equipment.map((e) => (
            <li key={e.id}>
              {e.name}
              {e.size && ` (${e.size})`}
              {e.is_base_pan && ' · Base pan'}
            </li>
          ))}
        </ul>
      </section>
      <section aria-label="Ingredients" className="space-y-2">
        <h3 className="font-semibold">Ingredients</h3>
        {copy.groups.map((g) => (
          <div key={g.id}>
            {g.name && <h4 className="font-medium">{g.name}</h4>}
            <ul className="space-y-1 text-sm">
              {g.lines.map((line) => (
                <li key={line.id}>
                  {[line.amount || line.no_measure_phrase, line.item, line.brand && `(${line.brand})`]
                    .filter(Boolean)
                    .join(' ')}
                  {line.optional && ' (optional)'}
                  {line.prep_note && (
                    <>
                      , <RefText text={line.prep_note} references={copy.references} />
                    </>
                  )}
                  {line.substitution_note && (
                    <span className="block text-muted">
                      <RefText text={line.substitution_note} references={copy.references} />
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
      {LEVELS.map(([level, name]) => {
        const revision = level === 'hobbyist' ? undefined : milestone.revisions[level]
        if (level !== 'hobbyist' && !revision) return null
        return (
          <section key={level} aria-label={`${name} steps`} className="space-y-2">
            <h3 className="font-semibold">{name}</h3>
            <Steps
              method={revision ? revision.method : copy.method}
              references={revision ? { ...copy.references, ...revision.references } : copy.references}
            />
            {revision && revision.sources.length > 0 && (
              <p className="text-sm text-muted">
                Sources:{' '}
                {revision.sources.map((s, n) => (
                  <span key={s.url}>
                    {n > 0 && ', '}
                    <a className="underline" href={s.url}>
                      {s.title || s.url}
                    </a>
                  </span>
                ))}
              </p>
            )}
          </section>
        )
      })}
      <section aria-label="Scales" className="space-y-3">
        <h3 className="font-semibold">Scales</h3>
        <div className="grid gap-4 md:grid-cols-3">
          {milestone.scales.map((scale) => (
            <ScaleCard key={scale.factor} scale={scale} />
          ))}
        </div>
      </section>
    </article>
  )
}

function FragmentRow({ label, value }: { label: string; value: string }) {
  return (
    <>
      <dt className="text-muted">{label}</dt>
      <dd>{value}</dd>
    </>
  )
}

function ScaleCard({ scale }: { scale: Scale }) {
  const o = scale.overrides
  const overridden = o && (o.pan || o.bake_time || o.oven_temperature !== null)
  return (
    <div aria-label={`Scale ${scale.label}`} role="group" className="space-y-1 rounded-2xl border border-line bg-card p-4 text-sm">
      <p className="font-semibold">{scale.label}</p>
      {!scale.available ? (
        <p className="text-muted">Not offered{scale.reason && `: ${scale.reason}`}</p>
      ) : (
        <>
          {scale.pan && <p>Pan: {scale.pan}</p>}
          {scale.yield && <p>Makes {scale.yield}</p>}
          {scale.bake_time && <p>Bake: {scale.bake_time}</p>}
          {scale.oven_temperature && <p>Oven: {scale.oven_temperature}</p>}
          {overridden && <p className="text-muted">Your overrides apply at this scale.</p>}
          <ul className="mt-2 space-y-0.5">
            {scale.groups.flatMap((g) =>
              g.lines.map((line, n) => (
                <li key={`${g.name}-${n}`}>
                  {line.amount} {line.item}
                </li>
              )),
            )}
          </ul>
        </>
      )}
    </div>
  )
}
