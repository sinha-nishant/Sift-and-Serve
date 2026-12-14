import { panelClass } from '../surfaces'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router'
import { queryKeys } from '../queryKeys'
import { CHIP_COLOURS } from './chipColours'
import { splitReferences, type ReferenceLabel, type Revision, type Scale } from './drafts'
import {
  versionDate,
  versionQuery,
  versionsQuery,
  REPLACES_PENDING,
  restoreVersion,
  type Version,
  type VersionList,
} from './versions'
import { errorMessage } from './signIn'
import { cardButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor } from './useAuthor'

// Versions (spec §7): a Recipe's history, one saved copy per Publish that changed it. The
// Author views one in full and can restore it as pending changes; a restore never goes live by
// itself, and publishing the restored changes saves a new Version.

function useSupabase(): { supabase?: SupabaseClient; problem?: string; loading: boolean } {
  const author = useAuthor()
  if (author.kind === 'signed-in') return { supabase: author.supabase, loading: false }
  if (author.kind === 'refused') return { problem: author.detail, loading: false }
  if (author.kind === 'error') return { problem: author.message, loading: false }
  return { loading: true }
}

// `/recipes/kitchen/recipes/<id>/versions`: the list, newest first, with number and date.
export function VersionsPage() {
  const { id = '' } = useParams()
  const { supabase, problem, loading } = useSupabase()
  const listed = useQuery(versionsQuery(supabase, id))
  const error = listed.error ? errorMessage(listed.error) : ''

  return (
    <VersionsView
      id={id}
      loading={loading || (!!supabase && !listed.data && !error)}
      error={problem ?? error}
      list={listed.data}
    />
  )
}

export type VersionsViewProps = {
  /** The Recipe's id, for its links. */
  id: string
  loading: boolean
  error: string
  list?: VersionList
}

/** A Recipe's Versions, newest first, with number and date. */
export function VersionsView({ id, loading, error, list }: VersionsViewProps) {
  return (
    <AdminFrame title="Versions" wide nav>
      {loading && <p className="text-muted">Loading…</p>}
      <ErrorText error={error} />
      {list && (
        <>
          <p>
            <Link className="underline" to={`/kitchen/recipes/${id}`}>
              {list.recipe.title}
            </Link>
          </p>
          {list.versions.length === 0 ? (
            <p className="text-muted">No Versions yet: one is saved at each Publish that changes the Recipe.</p>
          ) : (
            <ol aria-label="Versions" className="divide-y divide-line rounded-2xl border border-line bg-card">
              {list.versions.map((m) => (
                <li key={m.number} className="flex flex-wrap items-baseline gap-3 p-3">
                  <Link className="font-semibold underline" to={`/kitchen/recipes/${id}/versions/${m.number}`}>
                    Version {m.number}
                  </Link>
                  <span className="text-sm text-muted">{versionDate(m.published_at)}</span>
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

// `/recipes/kitchen/recipes/<id>/versions/<number>`: one Version in full, with Restore.
export function VersionPage() {
  const { id = '', number = '' } = useParams()
  const { supabase, problem, loading } = useSupabase()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const shown = useQuery(versionQuery(supabase, id, number))
  const version: Version | undefined = shown.data
  // Only for the state and whether changes are pending; if it fails, Restore asks anyway.
  // Undefined while the list loads, null if it failed.
  const listed = useQuery(versionsQuery(supabase, id))
  const recipe: VersionList['recipe'] | null | undefined = listed.isError ? null : listed.data?.recipe

  // Unknown (the list didn't load) counts as pending: better a needless warning than lost edits.
  const pending = recipe?.pending_changes ?? true

  // Still restoring once it worked: the Recipe's page opens.
  const restore = useMutation({
    mutationFn: (to: { supabase: SupabaseClient; replacePending: boolean }) =>
      restoreVersion(to.supabase, id, number, to.replacePending),
    onSuccess: () => {
      // The Recipe now has pending changes.
      void queryClient.invalidateQueries({ queryKey: queryKeys.versions(id), exact: true })
      navigate(`/kitchen/recipes/${id}`)
    },
    onError: (err) => {
      // Pending changes were made meanwhile: the next Restore warns first.
      if (errorMessage(err) === REPLACES_PENDING && listed.data) {
        queryClient.setQueryData<VersionList>(queryKeys.versions(id), {
          ...listed.data,
          recipe: { ...listed.data.recipe, pending_changes: true },
        })
      }
    },
  })
  const restoreError = restore.error ? errorMessage(restore.error) : ''
  const actionError =
    restoreError === REPLACES_PENDING ? 'You have pending changes now. Restore again to replace them.' : restoreError
  const error = actionError || (shown.error ? errorMessage(shown.error) : '')

  function askRestore() {
    if (!supabase) return
    if (pending && !window.confirm(`${REPLACES_PENDING} Restore this Version?`)) return
    restore.mutate({ supabase, replacePending: pending })
  }

  return (
    <VersionView
      id={id}
      number={number}
      loading={loading || (!!supabase && !version && !error)}
      problem={problem ?? ''}
      version={version}
      recipe={recipe}
      error={error}
      restoring={restore.isPending || restore.isSuccess}
      onRestore={askRestore}
    />
  )
}

export type VersionViewProps = {
  /** The Recipe's id, for its links. */
  id: string
  number: string
  loading: boolean
  /** Why the Author can't see it (sign-in). */
  problem: string
  version?: Version
  /** The Recipe's state and pending changes: undefined while loading, null if that failed. */
  recipe?: VersionList['recipe'] | null
  error: string
  restoring: boolean
  onRestore: () => void
}

/** One Version in full, with Restore as pending changes. */
export function VersionView({
  id,
  number,
  loading,
  problem,
  version,
  recipe,
  error,
  restoring,
  onRestore,
}: VersionViewProps) {
  const restorable = recipe == null || recipe.state === 'published' || recipe.state === 'unpublished'
  return (
    <AdminFrame title={`Version ${number}`} wide nav>
      {loading && <p className="text-muted">Loading…</p>}
      <ErrorText error={problem} />
      <p>
        <Link className="underline" to={`/kitchen/recipes/${id}/versions`}>
          All Versions
        </Link>
      </p>
      {version && (
        <>
          <section aria-label="Restore" className={`space-y-2 ${panelClass} text-sm`}>
            <p>
              Published {versionDate(version.version.published_at)}. Restoring makes this the
              Recipe’s pending changes for you to review; Readers see nothing new until you choose
              “Publish changes”.
              {recipe?.pending_changes && ` ${REPLACES_PENDING}`}
            </p>
            {restorable ? (
              <button type="button" className={cardButtonClass} disabled={restoring || recipe === undefined} onClick={onRestore}>
                {restoring ? 'Restoring…' : 'Restore as pending changes'}
              </button>
            ) : (
              <p className="text-muted">Only a published or unpublished Recipe can restore a Version.</p>
            )}
          </section>
          <VersionContent version={version} />
        </>
      )}
      <ErrorText error={error} />
    </AdminFrame>
  )
}

function RefText({ text, references }: { text: string; references: Record<string, ReferenceLabel> }) {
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

function Steps({ method, references }: { method: Revision['method']; references: Record<string, ReferenceLabel> }) {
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

function VersionContent({ version }: { version: Version }) {
  const copy = version.content
  return (
    <article className="space-y-6">
      {version.photo && (
        // Square, as Readers saw it (spec §9).
        <img
          src={version.photo.large}
          alt={copy.title}
          className="aspect-square w-full max-w-md rounded-card bg-photo object-cover"
        />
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
        const revision = level === 'hobbyist' ? undefined : version.revisions[level]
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
          {version.scales.map((scale) => (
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
