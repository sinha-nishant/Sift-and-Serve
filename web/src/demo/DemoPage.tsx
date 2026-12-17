import { skipToken, useMutation, useQuery, useQueryClient, type Query } from '@tanstack/react-query'
import { useCallback, useRef, useState, type ReactNode, type Ref } from 'react'
import { Link } from 'react-router'
import { RevisionSteps } from '../admin/CompareLevels'
import { estimateText, type Edit } from '../admin/drafts'
import { ReviewView, type ReviewDraft } from '../admin/Review'
import { Turnstile, type TurnstileHandle } from '../admin/Turnstile'
import { buttonClass, secondaryButtonClass } from '../buttons'
import {
  DemoError,
  demoConfigQuery,
  editDemoRun,
  fetchDemoRun,
  rewriteDemoRun,
  runFinished,
  startDemoRun,
  usedText,
  type DemoConfig,
  type DemoRun,
  type DemoStage,
  type StageName,
} from './demo'
import { queryKeys } from '../queryKeys'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'
import { recipeCardsQuery, showcaseCard } from '../reader/home'
import { BeforeAfter } from './BeforeAfter'
import { useAction } from '../useAction'
import { ChatDemo } from './ChatDemo'

// `/recipes/demo` (spec §6 Demo mode): anyone pastes a recipe and watches it processed, then
// rewritten for a Beginner and an Expert, and edits the processed recipe in the Author's own
// Review editor (`ReviewView`). "Rewrite with my edits" writes both levels again from the
// edited recipe. No sign-in and no photo; nothing is saved, and the page says so. Each run, and
// each rewrite, needs Turnstile's check, and an address gets 5 a day: the page says how many
// are used. While a stage runs, the page checks the run every 2 s (well under the Reader API's
// 60 a minute). While Recipe chat is on (the config's `chat`), a second drawing shows it at work.

const POLL_MS = 2000
const MAX_CHARACTERS = 50_000

export type DemoConfigState = { kind: 'loading' } | { kind: 'failed'; message: string } | { kind: 'loaded'; config: DemoConfig }

export function DemoPage() {
  const loaded = useQuery(demoConfigQuery())
  // The Showcase Recipe, as the finished example; without one (or if it can't be loaded) the
  // link isn't shown. The same query as the home page's cards, so it's asked for once.
  const showcase = useQuery({ ...recipeCardsQuery(), select: showcaseCard })
  const finished = showcase.data && { slug: showcase.data.slug, title: showcase.data.title }
  const config: DemoConfigState =
    loaded.data !== undefined
      ? { kind: 'loaded', config: loaded.data }
      : loaded.isError
        ? { kind: 'failed', message: loaded.error.message }
        : { kind: 'loading' }

  return (
    <DemoView config={config} finished={finished}>
      {config.kind === 'loaded' && config.config.available && config.config.siteKey && (
        <Demo config={config.config} siteKey={config.config.siteKey} />
      )}
    </DemoView>
  )
}

/** The Demo page: what it is, a button to a finished Recipe, and whether the demo is available;
 * `children` is the demo itself (DemoFormView, which says nothing is saved, and its run). */
export type FinishedRecipe = { slug: string; title: string }

export function DemoView({
  config,
  finished,
  children,
}: {
  config: DemoConfigState
  /** The oldest published Recipe, linked at Beginner as a finished example. */
  finished?: FinishedRecipe
  children?: ReactNode
}) {
  // The recipe box is there: "Paste your own" can point at it.
  const available = config.kind === 'loaded' && config.config.available
  return (
    <div className="flex min-h-screen flex-col bg-page text-ink">
      <SiteHeader current="demo" />
      <main className="mx-auto w-full max-w-4xl flex-1 px-4 pb-20 sm:px-6">
        <section data-tour="demo-summary" className="flex flex-col gap-4 pt-10 pb-4 sm:pt-14">
          <h1 className="font-display text-display leading-[1.08] font-bold tracking-[-0.02em]">
            Test-drive the recipe editor
          </h1>
          <p className="max-w-2xl text-lead text-muted">
            Paste any recipe. It becomes a structured recipe, checked for problems and rewritten for a
            beginner and an expert. Then edit it as an author does.
          </p>
          {(finished || available) && (
            <div className="flex flex-wrap gap-3 pt-2">
              {finished && (
                <Link
                  to={{ pathname: `/${finished.slug}`, search: '?level=beginner' }}
                  className={`${buttonClass} ${heroButton}`}
                >
                  See a finished Recipe: {finished.title}
                  <ArrowIcon d="M5 12h14M13 6l6 6-6 6" />
                </Link>
              )}
              {available && (
                <a href={`#${RECIPE_FORM_ID}`} className={`${secondaryButtonClass} ${heroButton}`}>
                  Paste your own
                  <ArrowIcon d="M12 5v14M6 13l6 6 6-6" />
                </a>
              )}
            </div>
          )}
        </section>
        <section aria-label="What a demo makes" className="flex flex-col gap-4 pb-4">
          <BeforeAfter />
        </section>
        {config.kind === 'loaded' && config.config.chat && (
          <section aria-label="What chat does" className="flex flex-col gap-4 pt-6 pb-4">
            <h2 className="font-display text-title">Missing something? Ask the recipe</h2>
            <p className="text-body max-w-2xl text-muted">
              On a published Recipe, a Reader can say what they don’t have. The chat answers, and
              changes the Recipe to match, in sage green.
            </p>
            <ChatDemo />
          </section>
        )}
        {config.kind === 'loading' && <p className="text-body text-muted">Loading…</p>}
        {config.kind === 'failed' && <p className="text-body" role="alert">{config.message}</p>}
        {config.kind === 'loaded' && !config.config.available && (
          <p className="text-body">The demo isn’t available right now. Try again another day.</p>
        )}
        {available && children}
        <p className="text-body mt-12 border-t border-line pt-6 text-muted">
          Publishing your own Recipes needs an account.{' '}
          <Link to="/join" className="underline">
            Ask to join
          </Link>
          .
        </p>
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

// How soon to check a run again: every 2 s while a stage runs, never once it's finished or gone
// (a 404: runs are kept 30 minutes), and after 4 s past any other failure (a 429 from the Reader
// limit, or a blip).
function nextCheck({ state: { data, error } }: Query<DemoRun, Error>): number | false {
  if (error) return error instanceof DemoError && error.status === 404 ? false : POLL_MS * 2
  return data !== undefined && runFinished(data) ? false : POLL_MS
}

function Demo({ config, siteKey }: { config: DemoConfig; siteKey: string }) {
  const queryClient = useQueryClient()
  const [text, setText] = useState('')
  const [token, setToken] = useState<string>()
  const [runId, setRunId] = useState<string>()
  const runKey = queryKeys.demoRun(runId ?? '')
  const { data: run, error: checkError } = useQuery({
    queryKey: runKey,
    queryFn: runId === undefined ? skipToken : ({ signal }) => fetchDemoRun(runId, signal),
    refetchInterval: nextCheck,
  })
  const turnstile = useRef<TurnstileHandle>(null)
  const results = useRef<HTMLDivElement>(null)

  // Today's runs used live in the settings' cache, so leaving and coming back keeps the count.
  const used = config.used
  const setUsed = useCallback(
    (n: number) => queryClient.setQueryData(queryKeys.demoConfig, (c) => c && { ...c, used: n }),
    [queryClient],
  )
  // A finished run is gone (404): the page says so and stops checking.
  const over = checkError instanceof DemoError && checkError.status === 404 ? checkError.message : ''

  const running = runId !== undefined && (run === undefined || !runFinished(run))
  const spent = used >= config.limit

  // The run as an edit or a rewrite answered it. A check that went out before that answer has
  // the recipe as it was: it's cancelled, so it can't replace this one.
  const show = useCallback(
    async (id: string, next: DemoRun) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.demoRun(id) })
      queryClient.setQueryData(queryKeys.demoRun(id), next)
    },
    [queryClient],
  )

  const save = useCallback(
    async (edit: Edit): Promise<ReviewDraft> => {
      if (runId === undefined) throw new Error('There is no demo run to edit.')
      const next = await editDemoRun(runId, edit)
      await show(runId, next)
      if (!next.recipe) throw new Error('There is nothing to edit yet.')
      return { recipe: next.recipe, working_copy: next.working_copy, lists: next.lists }
    },
    [runId, show],
  )

  // A rewrite's answer has the levels being written, so the checks start again on their own.
  function rewritten({ used: nowUsed, ...next }: DemoRun & { used: number }) {
    setUsed(nowUsed)
    if (runId !== undefined) void show(runId, next)
  }

  // "Run the demo": one of the day's runs, with its own Turnstile token.
  const start = useMutation({
    mutationFn: (ask: { text: string; token: string }) => startDemoRun(ask.text, ask.token),
    onSuccess: (started) => {
      setUsed(started.used)
      setRunId(started.id)
      results.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    },
    onError: (e) => {
      if (e instanceof DemoError && e.used !== undefined) setUsed(e.used)
    },
    // Each token is good for one run.
    onSettled: () => turnstile.current?.reset(),
  })
  const error = start.error ? start.error.message : ''

  return (
    <DemoFormView
      text={text}
      used={used}
      limit={config.limit}
      ready={token !== undefined}
      starting={start.isPending}
      running={running}
      error={error || over}
      captcha={!spent && <Turnstile ref={turnstile} siteKey={siteKey} onToken={setToken} />}
      onTextChange={setText}
      onStart={() => token && start.mutate({ text, token })}
      resultsRef={results}
      results={
        runId !== undefined && (
          <RunView
            run={run}
            runId={runId}
            siteKey={siteKey}
            spent={spent}
            save={save}
            onRewritten={rewritten}
            key={runId}
            onRefused={(e) => {
              if (e instanceof DemoError && e.used !== undefined) setUsed(e.used)
            }}
          />
        )
      }
    />
  )
}

export type DemoFormViewProps = {
  /** The pasted recipe. */
  text: string
  /** Demo runs used today, of `limit`. */
  used: number
  limit: number
  /** The CAPTCHA check has passed. */
  ready: boolean
  starting: boolean
  /** A run is under way. */
  running: boolean
  error: string
  /** The CAPTCHA widget (Turnstile). */
  captcha?: ReactNode
  onTextChange: (text: string) => void
  onStart: () => void
  /** The run: its stages, the Review editor and the rewritten levels. */
  results?: ReactNode
  resultsRef?: Ref<HTMLDivElement>
}

/** The Demo's paste form, how many of today's runs are used, and the run below it. */
const RECIPE_FORM_ID = 'your-recipe'
const RECIPE_BOX_ID = 'demo-recipe'
const DEMO_NOTE_ID = 'demo-note'

// The intro's two buttons are a size up from the site's usual pill: they're the page's first choice.
const heroButton = 'min-h-12 px-6 text-body'

function ArrowIcon({ d }: { d: string }) {
  return (
    <svg
      aria-hidden="true"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={d} />
    </svg>
  )
}

function InfoIcon() {
  return (
    <svg
      aria-hidden="true"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      className="shrink-0"
    >
      <circle cx="12" cy="12" r="9" />
      <path d="M12 11v5M12 8h.01" />
    </svg>
  )
}

export function DemoFormView({
  text,
  used,
  limit,
  ready,
  starting,
  running,
  error,
  captcha,
  onTextChange,
  onStart,
  results,
  resultsRef,
}: DemoFormViewProps) {
  const spent = used >= limit
  const blank = text.trim() === ''
  return (
    <>
      <form
        id={RECIPE_FORM_ID}
        className="mt-4 scroll-mt-6 space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          onStart()
        }}
      >
        <div>
          <label htmlFor={RECIPE_BOX_ID} className="block text-body font-semibold">
            Your recipe
          </label>
          <p
            id={DEMO_NOTE_ID}
            role="note"
            className="mt-2 flex items-center gap-2 rounded-xl bg-tip px-3 py-2 text-small font-semibold text-tip-ink"
          >
            <InfoIcon />
            This is a demo: nothing is saved, and it’s gone when you leave or after 30 minutes.
          </p>
          <textarea
            id={RECIPE_BOX_ID}
            aria-describedby={DEMO_NOTE_ID}
            className="mt-2 block h-64 w-full rounded border border-ink/30 bg-card/70 p-3 text-field"
            value={text}
            maxLength={MAX_CHARACTERS}
            placeholder="Paste a recipe: its title, ingredients and steps."
            onChange={(event) => onTextChange(event.target.value)}
          />
        </div>
        <p className="text-small text-muted" data-testid="demo-used">
          {usedText(used, limit)}
        </p>
        {captcha}
        <button type="submit" className={buttonClass} disabled={spent || blank || !ready || starting || running}>
          {starting ? 'Starting…' : running ? 'Running…' : 'Run the demo'}
        </button>
        {spent && !error && (
          <p className="text-small">
            All Demos Used. Reach out to the admin to create an account:{' '}
            <Link to="/join" className="underline">
              ask to join
            </Link>
            .
          </p>
        )}
        {error && (
          <p role="alert" className="text-small text-warn">
            {error}
          </p>
        )}
      </form>
      <div ref={resultsRef} className="scroll-mt-6">
        {results}
      </div>
    </>
  )
}

const STAGE_TITLES: Record<StageName, string> = {
  processing: 'Reading the recipe',
  beginner: 'Rewriting for a beginner',
  expert: 'Rewriting for an expert',
}

const STATE_TEXT: Record<DemoStage['state'], string> = {
  waiting: 'Waiting',
  running: 'Running',
  done: 'Done',
  failed: 'Failed',
  skipped: 'Not run',
}

/** A Demo run: its three Demo stages (a finished one inverted), then, once every stage has
 * finished, the processed recipe in the editor and the Beginner and Expert steps together. */
export function RunView({
  run,
  runId,
  siteKey,
  spent,
  save,
  onRewritten,
  onRefused,
}: {
  run: DemoRun | undefined
  runId: string
  siteKey: string
  spent: boolean
  save: (edit: Edit) => Promise<ReviewDraft>
  onRewritten: (next: DemoRun & { used: number }) => void
  onRefused: (error: unknown) => void
}) {
  // The editor and the levels stay hidden until every Demo stage has finished, then appear
  // together; once shown, the editor stays while "Rewrite with my edits" writes the levels again.
  const [shown, setShown] = useState(false)
  if (!shown && run !== undefined && runFinished(run)) setShown(true)
  if (run === undefined) return <p className="text-body mt-10 text-muted">Starting…</p>
  const { recipe, working_copy: copy, lists } = run
  return (
    <div className="mt-10 space-y-10">
      <section aria-label="Progress" className="space-y-3">
        {(['processing', 'beginner', 'expert'] as const).map((name) => (
          <StageRow key={name} title={STAGE_TITLES[name]} stage={run.stages[name]} />
        ))}
      </section>
      {shown && recipe && copy && lists && (
        <section aria-label="Your recipe in the editor" className="space-y-4">
          <h2 className="font-display text-title">Your recipe, in the editor</h2>
          <p className="text-body max-w-2xl text-muted">
            Change anything: an ingredient’s amount, a step’s words, or what a highlighted link points
            to. Each change is checked the way an author’s is.
          </p>
          <ReviewView draft={{ recipe, working_copy: copy, lists }} save={save} stale={false} onReload={() => {}} />
        </section>
      )}
      {shown && copy && (
        <Levels
          run={run}
          runId={runId}
          siteKey={siteKey}
          spent={spent}
          onRewritten={onRewritten}
          onRefused={onRefused}
        />
      )}
    </div>
  )
}

// The Beginner and Expert Revisions, and "Rewrite with my edits", which writes both again from
// the edited recipe: its own Turnstile check, one of the day's runs, and only once no Must fix
// remains (the Author's rule).
function Levels({
  run,
  runId,
  siteKey,
  spent,
  onRewritten,
  onRefused,
}: {
  run: DemoRun
  runId: string
  siteKey: string
  spent: boolean
  onRewritten: (next: DemoRun & { used: number }) => void
  onRefused: (error: unknown) => void
}) {
  const [token, setToken] = useState<string>()
  const turnstile = useRef<TurnstileHandle>(null)
  // "Rewrite with my edits", with its own Turnstile token.
  // useAction: RunView is also drawn in the design system, outside a QueryClientProvider.
  const rewrite = useAction({
    mutationFn: (ask: { token: string }) => rewriteDemoRun(runId, ask.token),
    onSuccess: onRewritten,
    onError: (e) => onRefused(e),
    // Each token is good for one run.
    onSettled: () => turnstile.current?.reset(),
  })
  const rewriting = rewrite.isPending
  const error = rewrite.error ? rewrite.error.message : ''
  const copy = run.working_copy!
  const revisions = run.revisions ?? {}
  const busy = !runFinished(run)
  const blocked = copy.issues.must_fix.length > 0
  const stale = Object.values(revisions).some((revision) => revision?.stale)

  return (
    <section id="section-revisions" aria-label="Rewritten steps" className="scroll-mt-6 space-y-4">
      <h2 className="font-display text-title">The steps, rewritten</h2>
      {stale && <p className="text-body">You changed the steps after these Revisions were written.</p>}
      {busy ? (
        // A rewrite: neither level shows until both are written.
        <p className="text-small text-muted">Both Revisions are being written…</p>
      ) : (
        <div className="grid gap-8 md:grid-cols-2">
          <Level title="For a beginner" name="Beginner" stage={run.stages.beginner} run={run} level="beginner" />
          <Level title="For an expert" name="Expert" stage={run.stages.expert} run={run} level="expert" />
        </div>
      )}
      {!busy && (
        <div className="space-y-3 rounded border border-ink/20 p-4">
          <p className="text-body">
            Edited the recipe? Have both Revisions written again from it. A rewrite counts as one of
            today’s demo runs.
          </p>
          {blocked ? (
            <p className="text-small">Fix the items marked “Must fix” first.</p>
          ) : (
            !spent && <Turnstile ref={turnstile} siteKey={siteKey} onToken={setToken} />
          )}
          <button
            type="button"
            className={buttonClass}
            disabled={blocked || spent || !token || rewriting}
            onClick={() => token && rewrite.mutate({ token })}
          >
            {rewriting ? 'Starting…' : 'Rewrite with my edits'}
          </button>
          {error && (
            <p role="alert" className="text-small text-warn">
              {error}
            </p>
          )}
        </div>
      )}
    </section>
  )
}

function Level({
  title,
  name,
  stage,
  run,
  level,
}: {
  title: string
  name: string
  stage: DemoStage
  run: DemoRun
  level: 'beginner' | 'expert'
}) {
  const revision = run.revisions?.[level]
  return (
    <section aria-label={title}>
      {/* 3px above text-body on phones (12px there), so the two headings stand out. */}
      <h3 className="mb-2 text-[15px]/5 font-semibold sm:text-body">{title}</h3>
      {stage.state === 'failed' ? (
        <p className="text-small text-warn">{stage.error}</p>
      ) : (
        <RevisionSteps title={name} revision={revision} references={run.working_copy?.references ?? {}} />
      )}
    </section>
  )
}

function StageRow({ title, stage }: { title: string; stage: DemoStage }) {
  const seconds =
    stage.elapsed_seconds === null ? '' : ` · ${stage.elapsed_seconds} s of about ${estimateText(stage)}`
  // A finished stage inverts: ink fill, page-coloured text.
  const done = stage.state === 'done'
  return (
    <div
      className={`rounded border p-4 transition-colors duration-300 motion-reduce:transition-none ${
        done ? 'border-ink bg-ink text-page' : 'border-ink/20'
      }`}
      data-testid={`stage-${title}`}
      data-state={stage.state}
    >
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="text-body font-semibold">{title}</h3>
        <span className={`text-small ${done ? 'text-page/75' : 'text-muted'}`}>
          {STATE_TEXT[stage.state]}
          {stage.state === 'skipped' ? '' : seconds}
        </span>
      </div>
      {stage.state === 'failed' && <p className="mt-2 text-small text-warn">{stage.error}</p>}
      {stage.state === 'running' && stage.progress && (
        <p className="mt-2 max-h-48 overflow-y-auto whitespace-pre-line border-l-2 border-ink/30 pl-3 text-small italic text-muted">
          {stage.progress}
        </p>
      )}
    </div>
  )
}
