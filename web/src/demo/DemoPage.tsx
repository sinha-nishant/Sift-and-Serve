import { useEffect, useRef, useState } from 'react'
import { Link } from 'react-router'
import { Turnstile, type TurnstileHandle } from '../admin/Turnstile'
import { buttonClass } from '../buttons'
import {
  DemoError,
  fetchDemoConfig,
  fetchDemoRun,
  runFinished,
  startDemoRun,
  usedText,
  type DemoConfig,
  type DemoLevel,
  type DemoRecipe,
  type DemoRun,
  type DemoStage,
  type DemoStep,
  type StageName,
} from './demo'

// `/recipes/demo` (spec §6 Demo mode): anyone pastes a recipe and watches it processed, then
// rewritten for a Beginner and an Expert. No sign-in and no photo; nothing is saved. Each run
// needs Turnstile's check, and an address gets 5 runs a day: the page says how many are used.
// While a run goes, the page checks it every 2 s (well under the Reader API's 60 a minute).

const POLL_MS = 2000
const MAX_CHARACTERS = 50_000

type Config = { kind: 'loading' } | { kind: 'failed'; message: string } | { kind: 'loaded'; config: DemoConfig }

export function DemoPage() {
  const [config, setConfig] = useState<Config>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    fetchDemoConfig(controller.signal)
      .then((c) => setConfig({ kind: 'loaded', config: c }))
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        setConfig({ kind: 'failed', message: error instanceof Error ? error.message : String(error) })
      })
    return () => controller.abort()
  }, [])

  return (
    <div className="min-h-screen bg-flour text-cocoa antialiased">
      <header className="mx-auto max-w-4xl px-5 pt-8 sm:pt-12">
        <p className="text-sm">
          <Link to="/" className="underline">
            Recipes
          </Link>
        </p>
        <h1 className="mt-3 font-display text-4xl leading-none sm:text-5xl">Try the recipe processor</h1>
        <p className="mt-3 max-w-2xl text-crumb">
          Paste any recipe. It’s read into a structured recipe, checked for problems, then its steps are
          rewritten twice: once for a beginner, once for an expert. Nothing you paste is saved.
        </p>
      </header>
      <main className="mx-auto max-w-4xl px-5 pb-24">
        {config.kind === 'loading' && <p className="mt-8 text-crumb">Loading…</p>}
        {config.kind === 'failed' && (
          <p role="alert" className="mt-8">
            {config.message}
          </p>
        )}
        {config.kind === 'loaded' && !config.config.available && (
          <p className="mt-8">The demo isn’t available right now. Try again another day.</p>
        )}
        {config.kind === 'loaded' && config.config.available && config.config.siteKey && (
          <Demo config={config.config} siteKey={config.config.siteKey} />
        )}
      </main>
    </div>
  )
}

function Demo({ config, siteKey }: { config: DemoConfig; siteKey: string }) {
  const [text, setText] = useState('')
  const [token, setToken] = useState<string>()
  const [used, setUsed] = useState(config.used)
  const [starting, setStarting] = useState(false)
  const [error, setError] = useState('')
  const [runId, setRunId] = useState<string>()
  const [run, setRun] = useState<DemoRun>()
  const turnstile = useRef<TurnstileHandle>(null)
  const results = useRef<HTMLDivElement>(null)

  const running = runId !== undefined && (run === undefined || !runFinished(run))
  const spent = used >= config.limit

  useEffect(() => {
    if (runId === undefined) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout> | undefined
    const check = () => {
      fetchDemoRun(runId, controller.signal)
        .then((next) => {
          setRun(next)
          if (!runFinished(next)) timer = setTimeout(check, POLL_MS)
        })
        .catch((e: unknown) => {
          if (controller.signal.aborted) return
          // A 429 from the Reader limit, or a blip: keep checking. A finished run is a 404.
          if (e instanceof DemoError && e.status === 404) setError(e.message)
          else timer = setTimeout(check, POLL_MS * 2)
        })
    }
    check()
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [runId])

  async function start() {
    if (!token) return
    setStarting(true)
    setError('')
    try {
      const started = await startDemoRun(text, token)
      setUsed(started.used)
      setRun(undefined)
      setRunId(started.id)
      results.current?.scrollIntoView({ behavior: 'smooth', block: 'start' })
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e))
      if (e instanceof DemoError && e.used !== undefined) setUsed(e.used)
    } finally {
      setStarting(false)
      // Each token is good for one run.
      turnstile.current?.reset()
    }
  }

  const blank = text.trim() === ''
  return (
    <>
      <form
        className="mt-8 space-y-4"
        onSubmit={(event) => {
          event.preventDefault()
          void start()
        }}
      >
        <label className="block">
          <span className="font-semibold">Your recipe</span>
          <textarea
            className="mt-2 block h-64 w-full rounded border border-cocoa/30 bg-white/70 p-3 text-sm"
            value={text}
            maxLength={MAX_CHARACTERS}
            placeholder="Paste a recipe: its title, ingredients and steps."
            onChange={(event) => setText(event.target.value)}
          />
        </label>
        <p className="text-sm text-crumb" data-testid="demo-used">
          {usedText(used, config.limit)}
        </p>
        {!spent && <Turnstile ref={turnstile} siteKey={siteKey} onToken={setToken} />}
        <button type="submit" className={buttonClass} disabled={spent || blank || !token || starting || running}>
          {starting ? 'Starting…' : running ? 'Running…' : 'Run the demo'}
        </button>
        {spent && !error && (
          <p className="text-sm">You’ve used today’s demo runs. Come back tomorrow for more.</p>
        )}
        {error && (
          <p role="alert" className="text-sm text-red-800">
            {error}
          </p>
        )}
      </form>
      <div ref={results} className="scroll-mt-6">
        {runId !== undefined && <RunView run={run} />}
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

function RunView({ run }: { run: DemoRun | undefined }) {
  if (run === undefined) return <p className="mt-10 text-crumb">Starting…</p>
  return (
    <div className="mt-10 space-y-10">
      <section aria-label="Progress" className="space-y-3">
        {(['processing', 'beginner', 'expert'] as const).map((name) => (
          <StageRow key={name} title={STAGE_TITLES[name]} stage={run.stages[name]} />
        ))}
      </section>
      {run.recipe && <RecipeView recipe={run.recipe} />}
      {(run.levels.beginner || run.levels.expert) && (
        <section aria-label="Rewritten steps">
          <h2 className="font-display text-3xl">The steps, rewritten</h2>
          <div className="mt-4 grid gap-8 md:grid-cols-2">
            <LevelView title="For a beginner" level={run.levels.beginner} stage={run.stages.beginner} />
            <LevelView title="For an expert" level={run.levels.expert} stage={run.stages.expert} />
          </div>
        </section>
      )}
    </div>
  )
}

function StageRow({ title, stage }: { title: string; stage: DemoStage }) {
  const seconds =
    stage.elapsed_seconds === null ? '' : ` · ${stage.elapsed_seconds} s of about ${stage.estimate_seconds} s`
  return (
    <div className="rounded border border-cocoa/20 p-4" data-testid={`stage-${title}`}>
      <div className="flex items-baseline justify-between gap-3">
        <h3 className="font-semibold">{title}</h3>
        <span className="text-sm text-crumb">
          {STATE_TEXT[stage.state]}
          {stage.state === 'skipped' ? '' : seconds}
        </span>
      </div>
      {stage.state === 'failed' && <p className="mt-2 text-sm text-red-800">{stage.error}</p>}
      {stage.state === 'running' && stage.progress && (
        <p className="mt-2 max-h-48 overflow-y-auto whitespace-pre-line border-l-2 border-cocoa/30 pl-3 text-sm italic text-crumb">
          {stage.progress}
        </p>
      )}
    </div>
  )
}

const ISSUE_TIERS = [
  ['must_fix', 'Must fix'],
  ['check', 'Check'],
  ['fyi', 'FYI'],
] as const

function RecipeView({ recipe }: { recipe: DemoRecipe }) {
  const issues = ISSUE_TIERS.filter(([tier]) => recipe.issues[tier].length > 0)
  return (
    <article aria-label="Processed recipe">
      <h2 className="font-display text-3xl">{recipe.title}</h2>
      <p className="mt-1 text-sm text-crumb">
        {[recipe.category, recipe.yield].filter(Boolean).join(', ')}
      </p>
      {recipe.headnote && <p className="mt-3 max-w-2xl">{recipe.headnote}</p>}
      {issues.length > 0 && (
        <section aria-label="Issues" className="mt-6 rounded border border-cocoa/20 p-4">
          <h3 className="font-semibold">What the checks found</h3>
          {issues.map(([tier, label]) => (
            <div key={tier} className="mt-3">
              <h4 className="text-sm font-semibold">{label}</h4>
              <ul className="mt-1 list-disc space-y-1 pl-5 text-sm">
                {recipe.issues[tier].map((text, i) => (
                  <li key={i}>{text}</li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      )}
      {recipe.equipment.length > 0 && (
        <section className="mt-6">
          <h3 className="font-semibold">Equipment</h3>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            {recipe.equipment.map((item, i) => (
              <li key={i}>{item}</li>
            ))}
          </ul>
        </section>
      )}
      <section className="mt-6">
        <h3 className="font-semibold">Ingredients</h3>
        {recipe.groups.map((group, i) => (
          <div key={i} className="mt-2">
            {group.name && <h4 className="text-sm font-semibold">{group.name}</h4>}
            <ul className="mt-1 list-disc space-y-1 pl-5">
              {group.lines.map((line, j) => (
                <li key={j}>{line}</li>
              ))}
            </ul>
          </div>
        ))}
      </section>
      <section className="mt-6">
        <h3 className="font-semibold">Method, as read</h3>
        <Steps steps={recipe.method} />
      </section>
    </article>
  )
}

function LevelView({ title, level, stage }: { title: string; level: DemoLevel | undefined; stage: DemoStage }) {
  return (
    <section aria-label={title}>
      <h3 className="font-semibold">{title}</h3>
      {level ? (
        <>
          <Steps steps={level.method} />
          {level.sources.length > 0 && (
            <div className="mt-4 text-sm">
              <h4 className="font-semibold">Sources</h4>
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {level.sources.map((s) => (
                  <li key={s.url}>
                    <a className="underline" href={s.url} target="_blank" rel="noopener noreferrer nofollow">
                      {s.title || s.url}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      ) : (
        <p className="mt-2 text-sm text-crumb">{stage.state === 'failed' ? stage.error : 'Not written yet.'}</p>
      )}
    </section>
  )
}

function Steps({ steps }: { steps: DemoStep[] }) {
  return (
    <ol className="mt-2 list-decimal space-y-3 pl-5">
      {steps.map((step) => (
        <li key={step.number}>
          {step.text}
          {step.substeps.length > 0 && (
            <ul className="mt-1 list-disc space-y-1 pl-5">
              {step.substeps.map((sub, i) => (
                <li key={i}>{sub}</li>
              ))}
            </ul>
          )}
        </li>
      ))}
    </ol>
  )
}
