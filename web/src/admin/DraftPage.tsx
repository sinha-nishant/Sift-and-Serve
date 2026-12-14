import { panelClass } from '../surfaces'
import type { SupabaseClient } from '@supabase/supabase-js'
import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useCallback, useEffect, useRef, useState, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { queryKeys } from '../queryKeys'
import {
  changeRevisionNote,
  clockSeconds,
  discardChanges,
  editRecipe,
  fetchDraft,
  isFinished,
  nextClock,
  POLL_MS,
  PublishError,
  pasteAgain,
  saveOverrides,
  publishRecipe,
  retryStage,
  recipeMoved,
  rewriteRevision,
  revisionsChanged,
  saveEdit,
  withRevisions,
  writeRevisions,
  type Draft,
  type Edit,
  type ProcessingStage,
  type PublishChangesStatus,
  type RevisionLevel,
  type StageClock,
  estimateText,
} from './drafts'
import { CompareLevels } from './CompareLevels'
import { PendingChanges } from './PendingChanges'
import { PhotoStep } from './PhotoStep'
import { PublishDialog, type PublishShown } from './PublishDialog'
import { fetchPhoto } from './photos'
import { ScalesStep, type SaveOverrides } from './ScalesStep'
import { PublishedStep, PublishStep, ReviewView } from './Review'
import { errorMessage } from './signIn'
import { cardButtonClass } from '../buttons'
import { AdminFrame, ErrorText } from './ui'
import { useAuthor, type AuthorStatus } from './useAuthor'

// `/recipes/kitchen/recipes/<id>`: a draft Recipe, by URL, so a reload or a closed tab comes back
// to it. While Processing runs on the server, the page checks every 5 s and shows the stage's
// state and its latest progress line (spec §6), with a spinner and a seconds clock that ticks
// every second between checks; then the Author reviews the processed draft. A failed stage says
// what went wrong and offers Retry, which starts the checks again.
export function DraftPage() {
  const { id = '' } = useParams()
  const author = useAuthor()
  const supabase = author.kind === 'signed-in' ? author.supabase : undefined

  return <DraftView author={author}>{supabase && <DraftSteps supabase={supabase} id={id} />}</DraftView>
}

/** A draft Recipe's page: its frame and the Author's sign-in; `children` is the draft itself
 * (DraftStepsView). */
export function DraftView({ author, children }: { author: AuthorStatus; children?: ReactNode }) {
  return (
    <AdminFrame title="New Recipe" wide="full" nav>
      {author.kind === 'loading' && <p className="text-muted">Loading…</p>}
      {author.kind === 'refused' && <ErrorText error={author.detail} />}
      {author.kind === 'error' && <ErrorText error={author.message} />}
      {author.kind === 'signed-in' && children}
    </AdminFrame>
  )
}

// The draft, checked every 5 s. Once it is processed, a check only compares the Working copy's
// version with the one on screen: one working copy, many devices, the last save wins, so a
// save from elsewhere shows "Changed on another device — reload" instead of replacing what the
// Author is editing (spec §6).
function useDraft(supabase: SupabaseClient, id: string) {
  const [draft, setDraft] = useState<Draft>()
  // Each stage's ticking clock, by stage.
  const [clocks, setClocks] = useState<Partial<Record<StageName, StageClock>>>({})
  const [error, setError] = useState('')
  const [stale, setStale] = useState(false)
  // Bumped by a reload (the forms start afresh) and by a Retry (checking starts again after it
  // stopped at a failed stage).
  const [generation, setGeneration] = useState(0)
  const [round, setRound] = useState(0)
  const shown = useRef<Draft | undefined>(undefined)
  // Moves on when a save starts and when it ends: a check that overlapped a save is ignored,
  // since the save's answer is newer.
  const saves = useRef(0)
  // Saves still waiting for their answer, and the number of the newest one started.
  const pending = useRef(0)
  const latestSave = useRef(0)

  const show = useCallback((next: Draft) => {
    shown.current = next
    setDraft(next)
  }, [])

  useEffect(() => {
    let cancelled = false
    let timer: ReturnType<typeof setTimeout> | undefined

    async function check() {
      const savesBefore = saves.current
      let failed = false
      try {
        const next = await fetchDraft(supabase, id)
        if (cancelled) return
        const seenAt = Date.now()
        setClocks((previous) => ({
          processing: nextClock(previous.processing, next.processing, seenAt),
          weight_lookups: nextClock(previous.weight_lookups, next.weight_lookups ?? null, seenAt),
          beginner: nextClock(previous.beginner, next.beginner ?? null, seenAt),
          expert: nextClock(previous.expert, next.expert ?? null, seenAt),
        }))
        setError('')
        // A failed Processing stays failed until it is retried: nothing more to check.
        failed = next.processing?.state === 'failed'
        const current = shown.current
        if (saves.current !== savesBefore || pending.current > 0) {
          // A save overlapped this check; its answer is newer.
        } else if (!current?.working_copy || !isFinished(current) || !isFinished(next)) {
          // Processing or the weight lookups are still filling the Working copy, or have just
          // finished filling it.
          show(next)
        } else if (recipeMoved(current, next)) {
          // Published, discarded, or "Publish changes" moved along (perhaps on another device).
          show(next)
        } else if (next.version !== current.version) {
          setStale(true)
        } else if (revisionsChanged(current, next)) {
          // Phase 2: the Revisions are written without touching the Working copy's version.
          show(withRevisions(current, next))
        }
      } catch (err) {
        if (cancelled) return
        setError(errorMessage(err))
      }
      if (!cancelled && !failed) timer = setTimeout(() => void check(), POLL_MS)
    }

    void check()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [supabase, id, generation, round, show])

  // A change the server answers with the new draft (a Review edit, Publish): a check that
  // overlaps it is ignored, since this answer is newer.
  const change = useCallback(
    async (request: () => Promise<Draft>): Promise<Draft> => {
      saves.current += 1
      pending.current += 1
      const mine = saves.current
      latestSave.current = mine
      try {
        const next = await request()
        // Saves can overlap (each section saves on its own): only the newest one's answer is
        // shown, so an older answer arriving late doesn't replace it.
        if (mine === latestSave.current) show(next)
        return next
      } finally {
        pending.current -= 1
        saves.current += 1
      }
    },
    [show],
  )

  const save = useCallback(
    (edit: Edit): Promise<Draft> => change(() => saveEdit(supabase, id, edit)),
    [supabase, id, change],
  )

  // Edit a Revision note (text) or remove it (null). Counted as a save, so a check that
  // overlapped it doesn't put the old notes back; merged into what is shown now, so a section
  // saved meanwhile is kept.
  const changeNote = useCallback(
    async (noteId: number, text: string | null): Promise<void> => {
      saves.current += 1
      pending.current += 1
      try {
        const next = await changeRevisionNote(supabase, id, noteId, text)
        if (shown.current) show(withRevisions(shown.current, next))
      } finally {
        pending.current -= 1
        saves.current += 1
      }
    },
    [supabase, id, show],
  )

  const reload = useCallback(() => {
    // Shown afresh: the forms start again from the saved draft.
    shown.current = undefined
    setDraft(undefined)
    setStale(false)
    setGeneration((g) => g + 1)
  }, [])

  const checkAgain = useCallback(() => setRound((n) => n + 1), [])

  return {
    draft,
    clocks,
    error,
    setError,
    show,
    stale,
    save,
    change,
    changeNote,
    reload,
    checkAgain,
    generation,
  }
}

function DraftSteps({ supabase, id }: { supabase: SupabaseClient; id: string }) {
  const {
    draft,
    clocks,
    error,
    setError,
    show,
    stale,
    save,
    change,
    changeNote,
    reload,
    checkAgain,
    generation,
  } = useDraft(supabase, id)
  const queryClient = useQueryClient()
  const [publishShown, setPublishShown] = useState<PublishShown>()
  const [goingLive, setGoingLive] = useState<{ changes: boolean }>()
  // Why Publish waits for the photo step ('' when it needn't): see PhotoStep.
  const [photoBusy, setPhotoBusy] = useState('')
  const [refusal, setRefusal] = useState<{
    message: string
    reasons: string[]
  }>()

  // What the Kitchen's other pages and the Reader's home page show of this Recipe: its state and
  // pending changes in the lists and on the Versions page, and whether it is live.
  const changedElsewhere = useCallback(() => {
    void queryClient.invalidateQueries({ queryKey: queryKeys.recipes })
    void queryClient.invalidateQueries({ queryKey: queryKeys.versions(id) })
    void queryClient.invalidateQueries({ queryKey: queryKeys.recipeCards })
  }, [queryClient, id])

  // "Edit" on a published Recipe: its live content is copied into pending changes, shown afresh.
  const edit = useMutation({
    mutationFn: () => editRecipe(supabase, id),
    onMutate: () => setError(''),
    onSuccess: () => {
      reload()
      changedElsewhere()
    },
    onError: (err) => setError(errorMessage(err)),
  })

  // The dialog's "live" half. The photo is only for the dialog: without it, it still says so.
  const showLive = useCallback(
    async (published: Draft, changes: boolean) => {
      const photo = await fetchPhoto(supabase, id).catch(() => null)
      setPublishShown({
        kind: 'live',
        title: published.recipe.title,
        slug: published.recipe.slug,
        photo: photo?.small ?? null,
        changes,
      })
    },
    [supabase, id],
  )

  // A background "Publish changes": live once the Recipe has no pending changes left; nothing
  // to show if it stopped at Needs attention (the Publish step says why).
  useEffect(() => {
    if (!goingLive || !draft || draft.publish_changes?.state === 'rewriting') return
    setGoingLive(undefined)
    if (draft.publish_changes == null && draft.recipe.state === 'published' && !draft.recipe.pending_changes) {
      void showLive(draft, goingLive.changes)
    }
  }, [draft, goingLive, showLive])

  // Publish, or Publish changes. `changes`: publishing changes to a Recipe that's already live,
  // rather than its first Publish.
  const publish = useMutation({
    mutationFn: async ({ changes }: { title: string; changes: boolean }) => {
      const published = await change(() => publishRecipe(supabase, id))
      if (published.publish_changes) {
        // "Publish changes" that rewrites stale Revisions first goes live in the background: the
        // Publish step says so meanwhile, and the dialog comes back when the 5 s check sees it live.
        setPublishShown(undefined)
        setGoingLive({ changes })
      } else {
        await showLive(published, changes)
      }
    },
    onMutate: ({ title }) => {
      setRefusal(undefined)
      setPublishShown({ kind: 'publishing', title })
    },
    onSuccess: changedElsewhere,
    onError: (err) => {
      setPublishShown(undefined)
      setRefusal({
        message: errorMessage(err),
        reasons: err instanceof PublishError ? err.reasons : [],
      })
    },
  })

  // Write the Revisions; the check picks up the queued stages.
  const write = useMutation({ mutationFn: () => writeRevisions(supabase, id), onSuccess: checkAgain })

  // Errors are shown by the form that asked; the check picks up the queued stage and the note.
  async function rewrite(level: RevisionLevel, instruction: string) {
    await rewriteRevision(supabase, id, level, instruction)
    checkAgain()
  }

  // Retry a failed stage; a refusal shows as the page's error.
  const retry = useMutation({
    mutationFn: (stage: string) => retryStage(supabase, id, stage),
    onSuccess: checkAgain,
    onError: (err) => setError(errorMessage(err)),
  })

  return (
    <>
      {publishShown && <PublishDialog shown={publishShown} onDone={() => setPublishShown(undefined)} />}
      <DraftStepsView
        id={id}
        draft={draft}
        error={error}
        clocks={clocks}
        stale={stale}
        generation={generation}
        retrying={retry.isPending ? retry.variables : ''}
        writing={write.isPending}
        writeError={write.error ? errorMessage(write.error) : ''}
        publishing={publish.isPending}
        photoBusy={photoBusy}
        refusal={refusal}
        editing={edit.isPending}
        save={save}
        changeNote={changeNote}
        saveOverrides={(factor, overrides) => saveOverrides(supabase, id, factor, overrides)}
        onShow={show}
        onReload={reload}
        onEdit={() => edit.mutate()}
        onPublish={() =>
          publish.mutate({ title: draft?.recipe.title ?? '', changes: Boolean(draft?.recipe.pending_changes) })
        }
        onWrite={() => write.mutate()}
        onRewrite={rewrite}
        onRetry={(stage) => retry.mutate(stage)}
        onDiscard={() => {
          setRefusal(undefined)
          return change(() => discardChanges(supabase, id)).then((discarded) => {
            changedElsewhere()
            return discarded
          })
        }}
        onPaste={(text) => pasteAgain(supabase, id, text)}
        photo={(editable) => (
          <PhotoStep
            supabase={supabase}
            id={id}
            title={draft?.recipe.title ?? ''}
            editable={editable}
            onBusy={setPhotoBusy}
          />
        )}
      />
    </>
  )
}

export type DraftStepsViewProps = {
  /** The Recipe's id, for its links. */
  id: string
  /** undefined while loading. */
  draft?: Draft
  error: string
  /** Each running stage's ticking clock. */
  clocks: Partial<Record<StageName, StageClock>>
  /** Saved on another device since it was shown. */
  stale: boolean
  /** Bumped by a reload: the Review forms start afresh. */
  generation: number
  /** The stage whose Retry is being sent, or ''. */
  retrying: string
  writing: boolean
  writeError: string
  publishing: boolean
  /** Why Publish waits for the photo (being cropped or uploaded), or ''. */
  photoBusy?: string
  refusal?: { message: string; reasons: string[] }
  editing: boolean
  save: (edit: Edit) => Promise<Draft>
  changeNote: (noteId: number, text: string | null) => Promise<void>
  saveOverrides: SaveOverrides
  /** Shows a draft the server answered with. */
  onShow: (draft: Draft) => void
  onReload: () => void
  onEdit: () => void
  onPublish: () => void
  onWrite: () => void
  onRewrite: (level: RevisionLevel, instruction: string) => Promise<void>
  onRetry: (stage: string) => void
  onDiscard: () => Promise<unknown>
  onPaste: (text: string) => Promise<unknown>
  /** The photo step (PhotoStep, or PhotoStepView with a sample photo). */
  photo: (editable: boolean) => ReactNode
}

/** A draft Recipe: Processing's progress, then Review, Compare Levels, Scales, the photo and
 * Publish, as its state allows. */
export function DraftStepsView({
  id,
  draft,
  error,
  clocks,
  stale,
  generation,
  retrying,
  writing,
  writeError,
  publishing,
  photoBusy = '',
  refusal,
  editing,
  save,
  changeNote,
  saveOverrides,
  onShow,
  onReload,
  onEdit,
  onPublish,
  onWrite,
  onRewrite,
  onRetry,
  onDiscard,
  onPaste,
  photo,
}: DraftStepsViewProps) {
  if (!draft) return error ? <ErrorText error={error} /> : <p className="text-muted">Loading…</p>
  const pending = draft.recipe.pending_changes === true
  const publishable = draft.recipe.state === 'draft' || (draft.recipe.state === 'published' && pending)
  if (draft.recipe.state === 'archived') {
    // Kept whole, but put away: it comes back as a draft from the recipe list's "Unarchive".
    return (
      <div className="space-y-6">
        <ErrorText error={error} />
        <ArchivedStep />
      </div>
    )
  }
  return (
    <div className="lg:grid lg:grid-cols-[232px_minmax(0,1fr)] lg:items-start lg:gap-8">
      <ProgressRail draft={draft} publishable={publishable} />
      <div className="min-w-0 space-y-6">
        <ErrorText error={error} />
        {draft.locked && (
          <p role="status" className="rounded-2xl bg-tip p-3 text-sm text-tip-ink">
            The Admin unpublished this Recipe. It can’t go live again until the Admin releases it.
          </p>
        )}
        {draft.admin_changed && (
          <p role="status" className="rounded-2xl bg-tip p-3 text-sm text-tip-ink">
            The Admin changed these pending changes.
          </p>
        )}
        {draft.recipe.first_published_at && (
          <p className="text-sm">
            <Link className="underline" to={`/kitchen/recipes/${id}/versions`}>
              Versions
            </Link>{' '}
            <span className="text-muted">(each Publish that changed it; view or restore one)</span>
          </p>
        )}
        {draft.recipe.state === 'unpublished' && (
          <UnpublishedStep
            onEdit={pending ? undefined : onEdit}
            editing={editing}
            status={draft.publish_changes}
          />
        )}
        {pending && (
          <PendingChanges draft={draft} onPaste={onPaste} onDiscard={onDiscard} onPasted={onReload} />
        )}
        {draft.processing && (
          <div id="step-processing" className="scroll-mt-6">
            <StageRow
              stage={draft.processing}
              clock={clocks.processing}
              label="Processing"
              title="Processing your Recipe"
              about="Ingredients, steps and every link between them."
              placeholder="Thinking it through…"
              retrying={retrying === 'processing'}
              onRetry={() => onRetry('processing')}
            />
          </div>
        )}
        {draft.weight_lookups && draft.processing?.state === 'done' && (
          <div id="step-weights" className="scroll-mt-6">
            <StageRow
              stage={draft.weight_lookups}
              clock={clocks.weight_lookups}
              label="Weight lookups"
              title="Looking up missing weights"
              about="Grams for liquids measured by volume, and volumes for weighed ingredients, each with its source."
              placeholder="Starting the lookups…"
              retrying={retrying === 'weight_lookups'}
              onRetry={() => onRetry('weight_lookups')}
            />
          </div>
        )}
        {draft.working_copy && (
          <div id="step-review" className="scroll-mt-6">
            <ReviewView key={generation} draft={draft} save={save} stale={stale} onReload={onReload} />
          </div>
        )}
        {draft.working_copy &&
          REVISION_STAGES.map(
            ({ level, label, title, about }) =>
              draft[level] && (
                <StageRow
                  key={level}
                  stage={draft[level]}
                  clock={clocks[level]}
                  label={label}
                  title={title}
                  about={about}
                  placeholder="Starting…"
                  retryLabel={`Retry ${label.replace(' Revision', '')}`}
                  retrying={retrying === level}
                  blocked={draft.working_copy!.issues.must_fix.length > 0}
                  onRetry={() => onRetry(level)}
                />
              ),
          )}
        {draft.working_copy && (
          <div id="step-compare" className="scroll-mt-6">
            <CompareLevels
              draft={draft}
              writing={writing}
              error={writeError}
              onWrite={onWrite}
              onRewrite={onRewrite}
              onChangeNote={changeNote}
            />
          </div>
        )}
        {draft.scales && (
          <div id="step-scales" className="scroll-mt-6">
            <ScalesStep scales={draft.scales} save={saveOverrides} onSaved={onShow} />
          </div>
        )}
        {draft.working_copy && (draft.recipe.state === 'draft' || pending) && isFinished(draft) && (
          // A published Recipe's new photo is a pending change: the live one stays until Publish.
          <div key="working-copy" id="step-photo" className="scroll-mt-6">
            {photo(true)}
          </div>
        )}
        {draft.recipe.state === 'published' && !pending && (
          <div key="live" id="step-photo" className="scroll-mt-6">
            {photo(false)}
          </div>
        )}
        {draft.recipe.state === 'published' && !pending && (
          <PublishedStep slug={draft.recipe.slug} onEdit={onEdit} editing={editing} />
        )}
        {draft.working_copy && publishable && isFinished(draft) && (
          <div id="step-publish" className="scroll-mt-6">
            <PublishStep
              mustFix={draft.working_copy.issues.must_fix}
              check={draft.working_copy.issues.check}
              onPublish={onPublish}
              publishing={publishing}
              waitFor={photoBusy}
              refusal={refusal}
              action={pending ? 'Publish changes' : 'Publish'}
              status={draft.publish_changes}
            />
          </div>
        )}
      </div>
    </div>
  )
}

type RailState = 'done' | 'running' | 'fix' | 'todo' | 'failed' | 'optional'

const DOTS: Record<RailState, string> = {
  done: 'bg-accent',
  running: 'bg-tm animate-pulse',
  fix: 'bg-warn',
  failed: 'bg-warn',
  todo: 'border-[1.5px] border-edge bg-card',
  optional: 'border-[1.5px] border-dashed border-edge bg-card',
}

const RAIL_WORDS: Record<RailState, string> = {
  done: 'done',
  running: 'running',
  fix: 'to fix',
  failed: 'failed',
  todo: 'not yet',
  optional: 'optional',
}

function stageRail(stage: ProcessingStage | null | undefined): RailState {
  if (!stage) return 'todo'
  return stage.state === 'done'
    ? 'done'
    : stage.state === 'failed'
      ? 'failed'
      : stage.state === 'running'
        ? 'running'
        : 'todo'
}

// Both Revisions written is done; either one running or failed shows that.
function revisionsRail(draft: Draft): RailState {
  const stages = [draft.beginner, draft.expert].filter((stage) => stage)
  const states = stages.map(stageRail)
  if (states.includes('failed')) return 'failed'
  if (states.includes('running')) return 'running'
  return states.length === 2 && states.every((state) => state === 'done') ? 'done' : 'todo'
}

// The draft's steps down the side (wide screens), each a link to its section with a status dot.
function ProgressRail({ draft, publishable }: { draft: Draft; publishable: boolean }) {
  const mustFix = draft.working_copy?.issues.must_fix.length ?? 0
  const finished = Boolean(draft.working_copy) && isFinished(draft)
  const pending = draft.recipe.pending_changes === true
  // As DraftStepsView shows the photo: a draft's or pending one, or a published Recipe's live one.
  const photoShown =
    (finished && (draft.recipe.state === 'draft' || pending)) || (draft.recipe.state === 'published' && !pending)
  const items: [string, string, RailState, boolean][] = [
    ['step-processing', 'Processed', stageRail(draft.processing), Boolean(draft.processing)],
    [
      'step-weights',
      'Weights looked up',
      stageRail(draft.weight_lookups),
      Boolean(draft.weight_lookups) && draft.processing?.state === 'done',
    ],
    [
      'step-review',
      mustFix ? `Review (${mustFix} to fix)` : 'Review',
      mustFix ? 'fix' : 'done',
      Boolean(draft.working_copy),
    ],
    ['step-compare', 'Compare Levels', revisionsRail(draft), Boolean(draft.working_copy)],
    ['step-scales', 'Scales', 'done', Boolean(draft.scales)],
    // The photo loads in its own section, so the rail can't say whether there is one.
    ['step-photo', 'Photo', 'optional', photoShown],
    ['step-publish', 'Publish', mustFix ? 'fix' : 'todo', finished && publishable],
  ]
  const shown = items.filter(([, , , show]) => show)
  if (shown.length === 0) return null
  return (
    <nav aria-label="Draft progress" className="hidden lg:sticky lg:top-6 lg:block">
      <Link to="/kitchen" className="text-sm text-muted no-underline hover:text-ink">
        ← All Recipes
      </Link>
      <h2 className="mt-5 mb-3 text-xs font-semibold tracking-wider text-faint uppercase">Draft progress</h2>
      <ol className="flex flex-col gap-0.5 text-sm">
        {shown.map(([anchor, label, state]) => (
          <li key={anchor}>
            <a
              href={`#${anchor}`}
              className="flex items-center gap-2.5 rounded-lg px-2.5 py-2 text-ink no-underline hover:bg-seg hover:text-ink"
            >
              <span aria-hidden="true" className={`size-2.5 shrink-0 rounded-full ${DOTS[state]}`} />
              {label}
              <span className="sr-only">, {RAIL_WORDS[state]}</span>
            </a>
          </li>
        ))}
      </ol>
      {publishable && mustFix > 0 && (
        <p className="mt-4 px-2.5 text-xs text-warn">
          Fix {mustFix} {mustFix === 1 ? 'item' : 'items'} before Publish.
        </p>
      )}
    </nav>
  )
}

// An unpublished Recipe (spec §7): Readers can't open it. It is republished from the recipe
// list; "Edit" starts pending changes from what was last live, as on a published one. A
// Republish with the changes shows here how it goes: rewriting, or why nothing went live.
export function UnpublishedStep({
  onEdit,
  editing,
  status,
}: {
  onEdit?: () => void
  editing: boolean
  status?: PublishChangesStatus | null
}) {
  return (
    <section
      aria-label="Unpublished"
      className={`space-y-2 ${panelClass} text-sm`}
    >
      <p className="font-semibold">Unpublished.</p>
      <p>
        Readers can’t open it. Republish it from the{' '}
        <Link to="/kitchen" className="underline">
          Recipe list
        </Link>
        {onEdit ? '.' : ', with these changes or with what was last live.'}
      </p>
      {status?.state === 'rewriting' && (
        <p role="status" className="text-muted">
          Publishing the changes: rewriting the stale Revisions first.
        </p>
      )}
      {status?.state === 'needs_attention' && (
        <div role="alert" className="text-warn">
          <p className="font-semibold">Needs attention: nothing went live.</p>
          <ul className="mt-1 list-disc pl-5">
            {status.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </div>
      )}
      {onEdit && (
        <button type="button" className={cardButtonClass} disabled={editing} onClick={onEdit}>
          {editing ? 'Opening…' : 'Edit'}
        </button>
      )}
    </section>
  )
}

export function ArchivedStep() {
  return (
    <section
      aria-label="Archived"
      className={`space-y-2 ${panelClass} text-sm`}
    >
      <p className="font-semibold">Archived.</p>
      <p>
        It is kept whole. Unarchive it from the{' '}
        <Link to="/kitchen" className="underline">
          Recipe list
        </Link>{' '}
        to edit it again: it comes back as a draft.
      </p>
    </section>
  )
}

type StageName = 'processing' | 'weight_lookups' | 'beginner' | 'expert'

// Phase 2's two stages, written in parallel. A failed one offers its own Retry; the other is kept.
const REVISION_STAGES = [
  {
    level: 'beginner',
    label: 'Beginner Revision',
    title: 'Writing the Beginner Revision',
    about: 'Plainer words, techniques explained, doneness cues and common mistakes, from a web search.',
  },
  {
    level: 'expert',
    label: 'Expert Revision',
    title: 'Writing the Expert Revision',
    about: 'Short and direct, keeping every warning, cue and target you wrote.',
  },
] as const

const STAGE_TEXT: Record<ProcessingStage['state'], string> = {
  waiting: 'Waiting to start',
  running: 'Running',
  done: 'Done',
  failed: 'Needs attention',
}

// A running stage's seconds, ticking every second in the browser between the 5 s checks.
function useElapsed(clock: StageClock | undefined): number | null {
  const [now, setNow] = useState(0)
  const ticking = clock !== undefined
  useEffect(() => {
    if (!ticking) return
    const timer = setInterval(() => setNow(Date.now()), 1000)
    return () => clearInterval(timer)
  }, [ticking])
  return clock ? clockSeconds(clock, now) : null
}

// Spins while a stage waits or runs; holds still for readers who ask for reduced motion.
function Spinner() {
  return (
    <span
      aria-hidden="true"
      data-testid="spinner"
      className="inline-block size-4 animate-spin rounded-full border-2 border-line-strong border-t-ink"
    />
  )
}

function StageRow({
  stage,
  clock,
  label,
  title,
  about,
  placeholder,
  retryLabel = 'Retry',
  retrying,
  blocked = false,
  onRetry,
}: {
  stage: ProcessingStage
  clock: StageClock | undefined
  label: string
  title: string
  about: string
  placeholder: string
  retryLabel?: string
  retrying: boolean
  // A Revision isn't retried while a Must fix remains (the server refuses it too, #80).
  blocked?: boolean
  onRetry: () => void
}) {
  const elapsed = useElapsed(clock)
  const seconds = elapsed === null ? '' : ` · ${elapsed} s of about ${estimateText(stage)}`
  const busy = stage.state === 'waiting' || stage.state === 'running'
  return (
    <section aria-label={label} className={panelClass}>
      <div className="flex items-baseline justify-between gap-3">
        <h2 className="flex items-center gap-2 font-semibold">
          {busy && <Spinner />}
          {title}
        </h2>
        <span className="text-sm text-muted" data-testid="stage-state">
          {STAGE_TEXT[stage.state]}
          {seconds}
        </span>
      </div>
      <p className="text-sm text-muted">{about}</p>
      {stage.state === 'failed' && (
        <div className="mt-2 space-y-2">
          <ErrorText error={stage.error ?? `${label} failed.`} />
          {stage.error_link && (
            <p className="text-sm">
              <a className="underline" href={stage.error_link.url} target="_blank" rel="noopener noreferrer">
                {stage.error_link.label}
              </a>
            </p>
          )}
          {stage.can_retry && (
            <div className="mt-3 space-y-2">
              <button
                type="button"
                className={cardButtonClass}
                disabled={retrying || blocked}
                onClick={onRetry}
              >
                {retrying ? 'Retrying…' : retryLabel}
              </button>
              {blocked && (
                <p className="text-center text-sm text-muted">Fix the items marked “Must fix” first.</p>
              )}
            </div>
          )}
        </div>
      )}
      {stage.state === 'running' && (
        <p className="mt-2 whitespace-pre-line border-l-2 border-line-strong pl-3 text-sm italic text-muted">
          {stage.progress || placeholder}
        </p>
      )}
    </section>
  )
}
