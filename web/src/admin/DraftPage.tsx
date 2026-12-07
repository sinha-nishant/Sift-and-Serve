import type { SupabaseClient } from '@supabase/supabase-js'
import { useEffect, useState } from 'react'
import { useParams } from 'react-router'
import {
  fetchDraft,
  isFinished,
  POLL_MS,
  retryStage,
  splitReferences,
  type Draft,
  type LookedUp,
  type ProcessingStage,
  type Reference,
  type WorkingCopy,
} from './drafts'
import { ScalesStep } from './ScalesStep'
import { errorMessage } from './signIn'
import { AdminFrame, buttonClass, ErrorText } from './ui'
import { useAuthor } from './useAuthor'

// `/recipes/admin/recipes/<id>`: a draft Recipe, by URL, so a reload or a closed tab comes back
// to it. While Processing runs on the server, the page checks every 5 s and shows the stage's
// state and its latest progress batch (spec §6); then it shows the processed draft. A failed
// stage says what went wrong and offers Retry, which starts the checks again.
export function DraftPage() {
  const { id = '' } = useParams()
  const author = useAuthor()
  const supabase = author.kind === 'signed-in' ? author.supabase : undefined

  return (
    <AdminFrame title="New recipe" wide>
      {author.kind === 'loading' && <p className="text-stone-600">Loading…</p>}
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {supabase && <DraftView supabase={supabase} id={id} />}
    </AdminFrame>
  )
}

function useDraft(supabase: SupabaseClient, id: string) {
  const [draft, setDraft] = useState<Draft>()
  const [error, setError] = useState('')
  // Bumped after a Retry, so checking starts again after it stopped at a failed stage.
  const [round, setRound] = useState(0)

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function check() {
      let finished = false
      try {
        const next = await fetchDraft(supabase, id)
        if (cancelled) return
        setDraft(next)
        setError('')
        finished = isFinished(next)
      } catch (err) {
        if (cancelled) return
        setError(errorMessage(err))
      }
      if (!finished) timer = setTimeout(() => void check(), POLL_MS)
    }

    void check()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [supabase, id, round])

  return { draft, error, setError, setDraft, checkAgain: () => setRound((n) => n + 1) }
}

function DraftView({ supabase, id }: { supabase: SupabaseClient; id: string }) {
  const { draft, error, setError, setDraft, checkAgain } = useDraft(supabase, id)
  const [retrying, setRetrying] = useState('')

  async function retry(stage: string) {
    setRetrying(stage)
    try {
      await retryStage(supabase, id, stage)
      checkAgain()
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setRetrying('')
    }
  }

  if (!draft) return error ? <ErrorText error={error} /> : <p className="text-stone-600">Loading…</p>
  return (
    <div className="space-y-6">
      <ErrorText error={error} />
      {draft.processing && (
        <StageRow
          stage={draft.processing}
          label="Processing"
          title="Processing your recipe"
          about="Ingredients, steps and every link between them."
          placeholder="Thinking it through…"
          retrying={retrying === 'processing'}
          onRetry={() => void retry('processing')}
        />
      )}
      {draft.weight_lookups && draft.processing?.state === 'done' && (
        <StageRow
          stage={draft.weight_lookups}
          label="Weight lookups"
          title="Looking up missing weights"
          about="Grams for liquids measured by volume, and volumes for weighed ingredients, each with its source."
          placeholder="Starting the lookups…"
          retrying={retrying === 'weight_lookups'}
          onRetry={() => void retry('weight_lookups')}
        />
      )}
      {draft.working_copy && <WorkingCopyView draft={draft.working_copy} />}
      {draft.scales && (
        <ScalesStep scales={draft.scales} supabase={supabase} id={id} onSaved={setDraft} />
      )}
    </div>
  )
}

const STAGE_TEXT: Record<ProcessingStage['state'], string> = {
  waiting: 'Waiting to start',
  running: 'Running',
  done: 'Done',
  failed: 'Needs attention',
}

function StageRow({
  stage,
  label,
  title,
  about,
  placeholder,
  retrying,
  onRetry,
}: {
  stage: ProcessingStage
  label: string
  title: string
  about: string
  placeholder: string
  retrying: boolean
  onRetry: () => void
}) {
  const seconds =
    stage.state === 'running' && stage.elapsed_seconds !== null
      ? ` · ${stage.elapsed_seconds} s of about ${stage.estimate_seconds} s`
      : ''
  return (
    <section aria-label={label} className="rounded border border-stone-200 p-4">
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="font-semibold">{title}</h2>
        <span className="text-sm text-stone-600" data-testid="stage-state">
          {STAGE_TEXT[stage.state]}
          {seconds}
        </span>
      </div>
      <p className="text-sm text-stone-600">{about}</p>
      {stage.state === 'failed' && (
        <div className="mt-2 space-y-2">
          <ErrorText error={stage.error ?? `${label} failed.`} />
          {stage.error_link && (
            <p className="text-sm">
              <a
                className="underline"
                href={stage.error_link.url}
                target="_blank"
                rel="noopener noreferrer"
              >
                {stage.error_link.label}
              </a>
            </p>
          )}
          {stage.can_retry && (
            <button type="button" className={buttonClass} disabled={retrying} onClick={onRetry}>
              {retrying ? 'Retrying…' : 'Retry'}
            </button>
          )}
        </div>
      )}
      {stage.state === 'running' && (
        <p className="mt-2 border-l-2 border-stone-300 pl-3 text-sm italic text-stone-600">
          {stage.progress || placeholder}
        </p>
      )}
    </section>
  )
}

// "Looked up: 214 g · source", linking to the page it came from.
function LookedUpValues({ values }: { values: LookedUp[] }) {
  if (values.length === 0) return null
  return (
    <div className="text-sm text-stone-600" data-testid="looked-up">
      {values.map((value, n) => (
        <span key={n} title={value.note}>
          {n > 0 && '; '}
          Looked up: {value.text} ·{' '}
          {value.source ? (
            <a className="underline" href={value.source} target="_blank" rel="noopener noreferrer">
              source
            </a>
          ) : (
            value.note
          )}
        </span>
      ))}
    </div>
  )
}

function Text({ text, references }: { text: string; references: Record<string, Reference> }) {
  return (
    <>
      {splitReferences(text, references).map((piece, n) =>
        typeof piece === 'string' ? (
          piece
        ) : (
          <span
            key={n}
            title={`${piece.ref}: ${piece.reference.kind.replace('_', ' ')}`}
            className="rounded bg-amber-100 px-1"
          >
            {piece.reference.label}
          </span>
        ),
      )}
    </>
  )
}

function WorkingCopyView({ draft }: { draft: WorkingCopy }) {
  const refs = draft.references
  return (
    <article className="space-y-6">
      <header>
        <h2 className="text-xl font-semibold">{draft.title}</h2>
        <p className="text-sm text-stone-600">
          {draft.category.name}
          {draft.category.is_new && ' (new Category, proposed)'}
          {' · '}
          {draft.yield ? `Makes ${draft.yield}` : 'Yield missing'}
          {draft.times.map((t) => ` · ${t.kind} ${t.text}`).join('')}
        </p>
        {draft.headnote && <p className="mt-2 whitespace-pre-wrap">{draft.headnote}</p>}
      </header>

      {(draft.issues.must_fix.length > 0 || draft.issues.check.length > 0) && (
        <section aria-label="Issues" className="space-y-2 text-sm">
          {draft.issues.must_fix.length > 0 && (
            <>
              <h3 className="font-semibold text-red-700">Must fix</h3>
              <ul className="list-disc pl-5">
                {draft.issues.must_fix.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </>
          )}
          {draft.issues.check.length > 0 && (
            <>
              <h3 className="font-semibold text-amber-800">Check</h3>
              <ul className="list-disc pl-5">
                {draft.issues.check.map((x) => (
                  <li key={x}>{x}</li>
                ))}
              </ul>
            </>
          )}
        </section>
      )}

      <section>
        <h3 className="font-semibold">Equipment</h3>
        <ul className="list-disc pl-5">
          {draft.equipment.map((e) => (
            <li key={e.name}>
              {e.name}
              {e.size && ` (${e.size})`}
              {e.is_base_pan && (e.proposed ? ' · Base pan, proposed' : ' · Base pan')}
            </li>
          ))}
          {draft.no_pan && <li>No pan</li>}
        </ul>
      </section>

      <section>
        <h3 className="font-semibold">Ingredients</h3>
        {draft.groups.map((group, g) => (
          <div key={g} className="mt-2">
            {group.name && <h4 className="font-medium">{group.name}</h4>}
            <ul className="list-disc pl-5">
              {group.lines.map((line, n) => (
                <li key={n}>
                  {line.amount && <strong>{line.amount}</strong>} {line.item}
                  {line.brand && ` (${line.brand})`}
                  {line.optional && ' (optional)'}
                  {line.prep_note && (
                    <>
                      , <Text text={line.prep_note} references={refs} />
                    </>
                  )}
                  {line.substitution_note && (
                    <div className="text-sm text-stone-600">
                      <Text text={line.substitution_note} references={refs} />
                    </div>
                  )}
                  <LookedUpValues values={line.looked_up} />
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>

      <section>
        <h3 className="font-semibold">Your steps</h3>
        <ol className="list-decimal space-y-1 pl-5">
          {draft.method.map((step, n) => (
            <li key={n}>
              <Text text={step.text} references={refs} />
              {step.substeps.length > 0 && (
                <ol className="list-decimal pl-5">
                  {step.substeps.map((sub, m) => (
                    <li key={m}>
                      <Text text={sub} references={refs} />
                    </li>
                  ))}
                </ol>
              )}
            </li>
          ))}
        </ol>
      </section>
    </article>
  )
}
