import { useContext, useEffect, useId, useState, useSyncExternalStore } from 'react'
import { Link, useParams } from 'react-router'
import { secondaryButtonClass } from '../buttons'
import { InitialRecipe } from './initialRecipe'
import { limitedMessage } from './limited'
import {
  DEFAULT_CHOICES,
  choicesQuery,
  fetchRecipe,
  type Choices,
  type Level,
  type Line,
  type Part,
  type ReaderRecipe,
  type ScaleChoice,
  type Step,
} from './recipe'

// The Reader's recipe page (spec §3, §8; prototype Variant D): one column, photo, title and
// facts, Equipment, Ingredients with the scale and grams controls and their Sources, then the
// Method with the Expertise Level control and step cards. Every number comes formatted from
// the server for the Reader's choices; the page only lays it out.
//
// RecipePage reads the slug from the address and loads the Recipe for the Reader's choices;
// RecipeView draws the page from what was loaded, so it renders anywhere (a design tool, a
// test) with a sample Recipe.

// A failure past the rate limit carries the server's message (limited.ts).
export type Loaded = { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' } | { kind: 'failed'; limited?: string }

export function RecipePage() {
  const { slug = '' } = useParams()
  // A new slug starts afresh at Hobbyist 1× with grams: choices aren't remembered.
  return <RecipeAt key={slug} slug={slug} />
}

function RecipeAt({ slug }: { slug: string }) {
  const [choices, setChoices] = useState<Choices>(DEFAULT_CHOICES)
  // The page the server rendered this HTML from (#82), when it is this Recipe's at the defaults:
  // the first view shows it, as the server did, and asks the API for nothing.
  const initial = useContext(InitialRecipe)
  const start = initial?.slug === slug && choicesQuery(choicesOf(initial)) === '' ? initial : undefined
  // Each page loaded so far, by its choices' query (so switching back is instant), and the
  // last one to arrive: while another is on its way, or if it fails, that one stays shown.
  const [pages, setPages] = useState((): Record<string, Loaded> =>
    start ? { '': { kind: 'found', recipe: start } } : {},
  )
  const [lastKey, setLastKey] = useState<string | undefined>(start ? '' : undefined)
  const key = choicesQuery(choices)
  const wanted = pages[key]

  useEffect(() => {
    if (wanted) return
    const controller = new AbortController()
    const keep = (result: Loaded) => setPages((now) => ({ ...now, [key]: result }))
    fetchRecipe(slug, choices, controller.signal)
      .then((result) => {
        if (key !== '' && result.kind === 'missing') throw new Error('Choice not offered')
        keep(result)
        setLastKey(key)
      })
      .catch((error: unknown) => {
        if (controller.signal.aborted) return
        keep({ kind: 'failed', limited: limitedMessage(error) })
        if (key === '') setLastKey(key)
      })
    return () => controller.abort()
  }, [slug, key, choices, wanted])

  const shownKey = wanted?.kind === 'found' || key === '' ? key : lastKey
  const shown = shownKey === undefined ? undefined : pages[shownKey]
  const switchFailed = key !== shownKey && wanted?.kind === 'failed'
  // After a failed switch the controls show the choices on screen.
  const showing = switchFailed && shown?.kind === 'found' ? choicesOf(shown.recipe) : choices

  const choose = (next: Partial<Choices>) => {
    const nextKey = choicesQuery({ ...showing, ...next })
    // Asking again for a choice that failed tries it again.
    if (pages[nextKey]?.kind === 'failed') {
      setPages(({ [nextKey]: _failed, ...rest }) => rest)
    }
    setChoices({ ...showing, ...next })
  }

  const title = shown?.kind === 'found' ? shown.recipe.title : ''
  useEffect(() => {
    if (!title) return
    const before = document.title
    // As the server fills it in for link previews and search engines (spec §11).
    document.title = `${title} · Recipes · Nishant Sinha`
    return () => {
      document.title = before
    }
  }, [title])

  return (
    <RecipeView
      loaded={shown}
      choices={showing}
      busy={wanted === undefined}
      switchFailed={switchFailed}
      switchLimited={switchFailed ? wanted.limited : undefined}
      onChoose={choose}
    />
  )
}

export type RecipeViewProps = {
  /** What was loaded: undefined while the first page is on its way. */
  loaded: Loaded | undefined
  /** The Reader's choices the controls show: Expertise Level, scale and grams. */
  choices: Choices
  /** A page for new choices is on its way. */
  busy: boolean
  /** The page for the choices asked for failed to load; the one shown stays. */
  switchFailed: boolean
  /** The rate limit's message when that is why the switch failed. */
  switchLimited?: string
  onChoose: (next: Partial<Choices>) => void
}

/** The Reader's recipe page: photo, title and facts, Equipment, Ingredients with the scale and
 * grams controls, then the Method with the Expertise Level control and step cards. */
export function RecipeView({ loaded, choices, busy, switchFailed, switchLimited, onChoose }: RecipeViewProps) {
  if (loaded?.kind === 'missing') return <RecipeNotFound />
  return (
    <div className="min-h-screen bg-flour text-cocoa antialiased">
      {loaded === undefined && <p className="mx-auto max-w-2xl px-5 py-10 text-crumb">Loading…</p>}
      {loaded?.kind === 'failed' && (
        <p role="alert" className="mx-auto max-w-2xl px-5 py-10">
          {loaded.limited ?? 'This recipe couldn’t be loaded. Please try again in a moment.'}
        </p>
      )}
      {loaded?.kind === 'found' && (
        <Recipe
          recipe={loaded.recipe}
          choices={choices}
          busy={busy}
          switchFailed={switchFailed}
          switchLimited={switchLimited}
          choose={onChoose}
        />
      )}
    </div>
  )
}

function choicesOf({ level, factor, grams }: ReaderRecipe): Choices {
  return { level, factor, grams }
}

export function RecipeNotFound() {
  return (
    <main className="min-h-screen bg-flour px-5 py-10 text-cocoa">
      <div className="mx-auto max-w-2xl">
        <h1 className="font-display text-3xl">Recipe not found</h1>
        <p className="mt-3 text-crumb">There’s no published recipe at this address.</p>
        <Link to="/" className="mt-4 inline-block font-semibold underline underline-offset-4">
          All recipes
        </Link>
      </div>
    </main>
  )
}

type RecipeProps = {
  recipe: ReaderRecipe
  choices: Choices
  busy: boolean
  switchFailed: boolean
  // The rate limit's message when that is why the switch failed.
  switchLimited?: string
  choose: (next: Partial<Choices>) => void
}

function Recipe({ recipe, choices, busy, switchFailed, switchLimited, choose }: RecipeProps) {
  return (
    <article aria-busy={busy} className="mx-auto max-w-2xl px-5 pb-24">
      {/* The 1600 px photo, straight from Supabase's CDN (spec §9), whole: never cropped. A
          Recipe without one starts at its title. */}
      {recipe.photo && (
        <img
          src={recipe.photo.large}
          alt={recipe.title}
          fetchPriority="high"
          className="-mx-5 block max-h-[75vh] w-[calc(100%+2.5rem)] max-w-none bg-[#2b1a15] object-contain sm:mx-0 sm:mt-6 sm:w-full sm:rounded-2xl"
        />
      )}

      <header className="pt-6">
        <h1 className="font-display text-4xl leading-tight sm:text-5xl">{recipe.title}</h1>
        {recipe.headnote && <p className="mt-3 text-lg leading-8 text-crumb italic">{recipe.headnote}</p>}
        <dl className="mt-4 flex flex-wrap gap-x-6 gap-y-1 text-sm">
          {recipe.makes && (
            <div>
              <dt className="inline text-crumb">Makes </dt>
              <dd className="inline font-semibold">{recipe.makes}</dd>
            </div>
          )}
          {recipe.pan && (
            <div>
              <dt className="inline text-crumb">Pan </dt>
              <dd className="inline font-semibold">{recipe.pan}</dd>
            </div>
          )}
        </dl>
        <nav className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2">
          <a
            href="#method"
            className="text-sm font-semibold underline decoration-line underline-offset-4 hover:decoration-pistachio"
          >
            Jump to method
          </a>
          <KeepScreenOn />
          <AuthorEdit slug={recipe.slug} />
        </nav>
      </header>

      {switchFailed && (
        <p role="alert" className="mt-6 rounded-xl bg-berry-soft px-4 py-3 text-sm text-berry">
          {switchLimited ?? 'That version couldn’t be loaded. Try again in a moment.'}
        </p>
      )}

      {recipe.equipment.length > 0 && (
        <section aria-labelledby="equipment" className="mt-10">
          <h2 id="equipment" className="mb-3 font-display text-2xl">
            Equipment
          </h2>
          <ul aria-label="Equipment" className="flex flex-wrap gap-2">
            {recipe.equipment.map((name, i) => (
              <li key={i} className="rounded-full bg-white px-3 py-1 text-sm ring-1 ring-line">
                {name}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="ingredients" className="mt-10">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 id="ingredients" className="font-display text-2xl">
            Ingredients
          </h2>
          <div className="flex flex-wrap items-center gap-4">
            <label className="inline-flex cursor-pointer items-center gap-2 text-sm font-semibold">
              <input
                type="checkbox"
                checked={choices.grams}
                onChange={(e) => choose({ grams: e.target.checked })}
                className="h-4 w-4 accent-pistachio"
              />
              Show grams
            </label>
            <ScaleControl scales={recipe.scales} factor={choices.factor} choose={(factor) => choose({ factor })} />
          </div>
        </div>
        {recipe.untested_warning && (
          <p role="status" className="mb-5 rounded-xl bg-berry-soft px-4 py-3 text-sm text-berry">
            <FirstSentenceBold text={recipe.untested_warning} />
          </p>
        )}
        {recipe.groups.map((group, i) => (
          <div key={i} className="mb-5">
            {group.name && <h3 className="mb-1.5 text-sm font-semibold text-pistachio">{group.name}</h3>}
            <ul className="space-y-1.5">
              {group.lines.map((line, j) => (
                <IngredientLine key={j} line={line} />
              ))}
            </ul>
          </div>
        ))}
      </section>

      {recipe.sources.length > 0 && (
        <section id="sources" aria-labelledby="sources-heading" className="mt-6 scroll-mt-4 text-sm text-crumb">
          <h2 id="sources-heading" className="font-semibold text-cocoa">
            Sources
          </h2>
          <p className="mt-1">Gram weights marked * were looked up, not weighed by the author.</p>
          <ul className="mt-2 space-y-1">
            {recipe.sources.map((s, i) => (
              <li key={i}>
                <span className="text-cocoa">{s.item}</span>:{' '}
                {s.sources.map((source, j) => (
                  <span key={j}>
                    {j > 0 && ', '}
                    {source.url ? (
                      <a href={source.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
                        {source.name}
                      </a>
                    ) : (
                      source.name
                    )}
                  </span>
                ))}
              </li>
            ))}
          </ul>
        </section>
      )}

      <section id="method" aria-labelledby="method-heading" className="mt-10 scroll-mt-4">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <h2 id="method-heading" className="font-display text-2xl">
            Method
          </h2>
          <LevelControl level={choices.level} levels={recipe.levels} choose={(level) => choose({ level })} />
        </div>
        {recipe.thermometer_warning && (
          <p role="note" className="mb-4 rounded-xl bg-butter/60 px-4 py-3 text-sm">
            <b>This recipe needs a food thermometer.</b>
          </p>
        )}
        {recipe.opening_note && <p className="mb-4 leading-7">{recipe.opening_note}</p>}
        <ol className="space-y-4">
          {recipe.method.map((step) => (
            <li key={step.number}>
              <StepCard step={step} />
            </li>
          ))}
        </ol>
        {recipe.method_sources.length > 0 && (
          <p className="mt-5 text-sm text-crumb">
            <span className="font-semibold text-cocoa">Sources</span> for the beginner tips:{' '}
            {recipe.method_sources.map((source, i) => (
              <span key={i}>
                {i > 0 && ', '}
                <a href={source.url} target="_blank" rel="noreferrer" className="underline underline-offset-2">
                  {source.title || hostOf(source.url)}
                </a>
              </span>
            ))}
          </p>
        )}
      </section>
    </article>
  )
}

// "Not tested at double size." in bold, then the rest of the warning.
function FirstSentenceBold({ text }: { text: string }) {
  const [, first = text, rest = ''] = /^([^.]*\.)\s*(.*)$/.exec(text) ?? []
  return (
    <>
      <b>{first}</b> {rest}
    </>
  )
}

// A source's site, for one the model gave no title.
function hostOf(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, '')
  } catch {
    return url
  }
}

// ---------- the Reader's controls ----------

const segment = 'inline-flex rounded-full bg-white p-1 ring-1 ring-line'

function segmentButton(on: boolean, disabled = false) {
  const state = on
    ? 'bg-cocoa text-flour'
    : disabled
      ? 'cursor-not-allowed text-crumb/50 line-through decoration-1'
      : 'text-cocoa hover:bg-pistachio-soft'
  return `rounded-full px-3.5 py-1.5 text-sm font-semibold transition ${state}`
}

const LEVELS: [Level, string][] = [
  ['beginner', 'Beginner'],
  ['hobbyist', 'Hobbyist'],
  ['expert', 'Expert'],
]

const DISCLAIMER = 'AI-written from the Hobbyist version. Amounts, times and temperatures are unchanged.'

function LevelControl({
  level,
  levels,
  choose,
}: {
  level: Level
  levels: Level[]
  choose: (level: Level) => void
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <div role="radiogroup" aria-label="Expertise level" className={segment}>
        {LEVELS.filter(([value]) => levels.includes(value)).map(([value, label]) => (
          <button
            key={value}
            type="button"
            role="radio"
            aria-checked={value === level}
            onClick={() => choose(value)}
            className={segmentButton(value === level)}
          >
            {label}
          </button>
        ))}
      </div>
      {level !== 'hobbyist' && <p className="max-w-[16rem] text-xs leading-snug text-crumb">{DISCLAIMER}</p>}
    </div>
  )
}

function ScaleControl({
  scales,
  factor,
  choose,
}: {
  scales: ScaleChoice[]
  factor: number
  choose: (factor: ScaleChoice['factor']) => void
}) {
  // An unavailable scale says why on hover (its title) or on a tap (this note).
  const [why, setWhy] = useState('')
  const noteId = useId()
  return (
    <div className="relative">
      <div role="radiogroup" aria-label="Batch size" className={segment}>
        {scales.map((scale) => (
          <button
            key={scale.factor}
            type="button"
            role="radio"
            aria-checked={scale.factor === factor}
            aria-disabled={!scale.available || undefined}
            aria-describedby={!scale.available && why === scale.reason ? noteId : undefined}
            aria-label={scale.available ? undefined : `${scale.label}, unavailable`}
            title={scale.available ? undefined : scale.reason}
            onClick={() => {
              if (scale.available) {
                setWhy('')
                choose(scale.factor)
              } else setWhy(why === scale.reason ? '' : scale.reason)
            }}
            className={segmentButton(scale.factor === factor, !scale.available)}
          >
            {scale.label}
          </button>
        ))}
      </div>
      {why && (
        <p
          id={noteId}
          role="status"
          className="absolute right-0 z-10 mt-2 w-60 rounded-xl bg-cocoa px-3 py-2 text-xs leading-snug text-flour shadow-lg"
        >
          {why}
        </p>
      )}
    </div>
  )
}

// For a browser fact read once, with a different answer on the server (useSyncExternalStore).
const unchanging = () => () => {}

// Whether this browser holds a Supabase Auth session: the Admin area keeps it in localStorage
// as `sb-<project>-auth-token` (admin/supabase.ts). Read without supabase-js, which Reader pages
// never load; the Admin area checks the session itself before anything is edited.
function hasAuthorSession(storage: Storage | undefined = globalThis.localStorage): boolean {
  try {
    if (!storage) return false
    for (let i = 0; i < storage.length; i++) {
      if (/^sb-.+-auth-token$/.test(storage.key(i) ?? '')) return true
    }
  } catch {
    // Storage blocked (private mode, say): not signed in here.
  }
  return false
}

// "Edit", only when the Author is signed in on this browser (spec §8): opens the Publishing flow
// at Review for this Recipe's pending changes. Readers never see it.
function AuthorEdit({ slug }: { slug: string }) {
  // Never in the server's HTML (it can't know), so hydration matches; shown just after.
  const signedIn = useSyncExternalStore(unchanging, () => hasAuthorSession(), () => false)
  if (!signedIn) return null
  return (
    <Link
      to={`/admin/edit/${encodeURIComponent(slug)}`}
      className={secondaryButtonClass}
    >
      Edit
    </Link>
  )
}

// Keeps a phone's screen awake while the Reader bakes (Screen Wake Lock API). A lock lapses
// when the page is hidden, so it's taken again when the page comes back.
function KeepScreenOn() {
  const [on, setOn] = useState(false)
  // Not in the server's HTML, like the Edit link.
  const supported = useSyncExternalStore(unchanging, () => 'wakeLock' in navigator, () => false)

  useEffect(() => {
    if (!on) return
    let lock: WakeLockSentinel | undefined
    let asking = false
    let done = false
    const acquire = () => {
      // One lock at a time: none while one is held or on its way.
      if (asking || (lock && !lock.released)) return
      asking = true
      navigator.wakeLock
        .request('screen')
        .then((sentinel) => {
          if (done) void sentinel.release()
          else lock = sentinel
        })
        .catch(() => setOn(false))
        .finally(() => {
          asking = false
        })
    }
    const onVisible = () => {
      if (document.visibilityState === 'visible') acquire()
    }
    acquire()
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      done = true
      document.removeEventListener('visibilitychange', onVisible)
      void lock?.release()
    }
  }, [on])

  if (!supported) return null
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={() => setOn(!on)}
      className={`${secondaryButtonClass} ${on ? 'text-pistachio' : ''}`}
    >
      {on ? 'Screen stays on ✓' : 'Keep screen on'}
    </button>
  )
}

// ---------- ingredients and steps ----------

function IngredientLine({ line }: { line: Line }) {
  return (
    <li className="grid grid-cols-[7.5rem_1fr] gap-3 sm:grid-cols-[10.5rem_1fr]">
      <span className="font-semibold tabular-nums">
        {line.amount}
        {line.looked_up && (
          <a href="#sources" aria-label="Looked up: see Sources" className="ml-0.5 text-pistachio no-underline">
            *
          </a>
        )}
      </span>
      <span>
        {line.item}
        {line.brand && <span className="text-crumb"> · {line.brand}</span>}
        {line.prep_note && <span className="text-crumb">, {line.prep_note}</span>}
        {line.optional && <span className="text-crumb"> (optional)</span>}
        {line.substitution_note && (
          <span className="mt-0.5 block text-xs text-crumb">Swap: {line.substitution_note}</span>
        )}
      </span>
    </li>
  )
}

function StepCard({ step }: { step: Step }) {
  return (
    <article
      aria-label={`Step ${step.number}`}
      className="rounded-3xl bg-white p-5 ring-1 ring-line break-inside-avoid sm:p-7"
    >
      <div className="flex items-baseline gap-3">
        <span aria-hidden="true" className="font-display text-4xl text-pistachio">
          {step.number}
        </span>
        <span className="text-sm text-crumb">{`${step.number} of ${step.of}`}</span>
      </div>
      {step.needs.length > 0 && (
        <ul aria-label="You’ll need" className="mt-3 flex flex-wrap gap-1.5">
          {step.needs.map((need, i) => (
            <li key={i} className="rounded-full bg-butter/60 px-3 py-1 text-sm">
              <span className="font-semibold">{need.amount}</span> {need.item}
            </li>
          ))}
        </ul>
      )}
      <p className="mt-3 text-lg leading-8">
        <StepText parts={step.parts} />
      </p>
      {step.substeps.length > 0 && (
        <ol className="mt-3 space-y-2 border-l-2 border-pistachio-soft pl-4">
          {step.substeps.map((sub) => (
            <li key={sub.number} className="leading-7">
              <span className="mr-1.5 text-crumb tabular-nums">{sub.number}</span>
              <StepText parts={sub.parts} />
            </li>
          ))}
        </ol>
      )}
    </article>
  )
}

// Temperatures and times stand out; everything else reads as plain text.
function StepText({ parts }: { parts: Part[] }) {
  return parts.map((part, i) =>
    part.kind === 'temperature' || part.kind === 'duration' ? (
      <strong key={i} className="font-semibold">
        {part.text}
      </strong>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}
