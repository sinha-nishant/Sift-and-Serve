import { useContext, useEffect, useId, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Link, useParams } from 'react-router'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'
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

// The Reader's recipe page (spec §3, §8; Claude Design, "Recipe · laptop"): title, headnote and
// facts beside the photo, Equipment as tiles, then Ingredients (scale, measurements, Sources)
// beside the Method (Expertise Level, steps the Reader taps off as they finish them). Every number comes formatted from
// the server for the Reader's choices; the page only lays it out.
//
// RecipePage reads the slug from the address and loads the Recipe for the Reader's choices;
// RecipeView draws the page from what was loaded, so it renders anywhere (a design tool, a
// test) with a sample Recipe.

// A failure past the rate limit carries the server's message (limited.ts).
export type Loaded =
  { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' } | { kind: 'failed'; limited?: string }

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

/** The Reader's recipe page: title, facts and photo, Equipment, then Ingredients with the scale
 * and measurement controls beside the Method with the Expertise Level control and its steps. */
export function RecipeView({
  loaded,
  choices,
  busy,
  switchFailed,
  switchLimited,
  onChoose,
}: RecipeViewProps) {
  if (loaded?.kind === 'missing') return <RecipeNotFound />
  return (
    <ReaderFrame>
      {loaded === undefined && <p className="py-10 text-muted">Loading…</p>}
      {loaded?.kind === 'failed' && (
        <p role="alert" className="py-10">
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
    </ReaderFrame>
  )
}

// The page's header, its width and its footer.
function ReaderFrame({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-page text-ink">
      <SiteHeader />
      <main className="mx-auto w-full max-w-[1120px] flex-1 px-4 pb-20 sm:px-6">{children}</main>
      <SiteFooter
        link={
          <Link to="/" className={footerLinkClass}>
            More recipes
          </Link>
        }
      />
    </div>
  )
}

function choicesOf({ level, factor, grams }: ReaderRecipe): Choices {
  return { level, factor, grams }
}

export function RecipeNotFound() {
  return (
    <ReaderFrame>
      <div className="max-w-2xl py-16">
        <h1 className="font-display text-4xl font-bold tracking-[-0.02em]">Recipe not found</h1>
        <p className="mt-3 text-muted">There’s no published recipe at this address.</p>
        <Link
          to="/"
          className="mt-4 inline-block font-semibold text-accent no-underline hover:text-accent-hover"
        >
          All recipes
        </Link>
      </div>
    </ReaderFrame>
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

// The page's white boxes.
const card = 'rounded-[20px] border border-line bg-card p-5 sm:p-7'
const h2 = 'font-display text-[22px] font-bold sm:text-[26px]'

function Recipe({ recipe, choices, busy, switchFailed, switchLimited, choose }: RecipeProps) {
  return (
    <article aria-busy={busy}>
      <nav aria-label="Breadcrumb" className="pt-6 pb-2 text-sm">
        <Link to="/" className="text-muted no-underline hover:text-ink">
          ← All recipes
        </Link>
      </nav>

      <header
        className={`grid items-center gap-8 pt-4 pb-10 lg:gap-12 ${recipe.photo ? 'md:grid-cols-2' : ''}`}
      >
        <div className="flex max-w-[640px] flex-col gap-5">
          <h1 className="font-display text-[36px] leading-[1.08] font-bold tracking-[-0.02em] sm:text-[48px]">
            {recipe.title}
          </h1>
          {recipe.headnote && <p className="text-lg text-muted">{recipe.headnote}</p>}
          {(recipe.makes || recipe.pan || recipe.time) && (
            <dl className="grid grid-cols-2 gap-3 border-y border-line py-4 sm:grid-cols-3">
              {recipe.makes && <Fact label="Makes" value={recipe.makes} />}
              {recipe.time && <Fact label="Time" value={recipe.time} />}
              {recipe.pan && <Fact label="Pan" value={recipe.pan} />}
            </dl>
          )}
          <div className="flex flex-wrap gap-3">
            <a
              href="#method"
              className="inline-flex min-h-11 items-center rounded-full bg-accent px-[22px] py-3 text-[15px] font-semibold text-on-accent no-underline hover:bg-accent-hover hover:text-on-accent"
            >
              Jump to method
            </a>
            <KeepScreenOn />
            <AuthorEdit slug={recipe.slug} />
          </div>
        </div>
        {/* The 1600 px photo, straight from Supabase's CDN (spec §9), whole: never cropped. */}
        {recipe.photo && (
          <img
            src={recipe.photo.large}
            alt={recipe.title}
            fetchPriority="high"
            className="block max-h-[75vh] w-full rounded-[20px] bg-photo object-contain"
          />
        )}
      </header>

      {switchFailed && (
        <p
          role="alert"
          className="mb-6 rounded-2xl border border-warn-line bg-warn-soft px-4 py-3 text-sm text-warn"
        >
          {switchLimited ?? 'That version couldn’t be loaded. Try again in a moment.'}
        </p>
      )}

      {recipe.equipment.length > 0 && (
        <section aria-labelledby="equipment" className={`${card} mb-8 sm:mb-12`}>
          <h2 id="equipment" className="mb-4 font-display text-xl font-bold">
            Equipment
          </h2>
          <ul aria-label="Equipment" className="flex flex-wrap gap-x-5 gap-y-4">
            {recipe.equipment.map((name, i) => (
              <li
                key={i}
                className="flex w-[92px] flex-col items-center gap-2 text-center text-[13px] leading-[1.35]"
              >
                <span className="flex size-16 items-center justify-center rounded-2xl border border-tile-line bg-tile">
                  <EquipmentIcon name={name} />
                </span>
                {name}
              </li>
            ))}
          </ul>
        </section>
      )}

      <div className="flex flex-wrap items-start gap-6">
        <section
          aria-labelledby="ingredients"
          className={`${card} flex min-w-0 flex-[1_1_300px] flex-col gap-[18px] lg:max-w-[400px]`}
        >
          <h2 id="ingredients" className={h2}>
            Ingredients
          </h2>
          <ScaleControl
            scales={recipe.scales}
            factor={choices.factor}
            choose={(factor) => choose({ factor })}
          />
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-sm text-muted">Measurements</span>
            <Segmented
              label="Measurements"
              small
              options={[
                [false, 'As written'],
                [true, 'With grams'],
              ]}
              value={choices.grams}
              choose={(grams) => choose({ grams })}
            />
          </div>
          {recipe.untested_warning && (
            <p role="status" className="rounded-xl bg-warn-soft px-4 py-3 text-sm text-warn">
              <FirstSentenceBold text={recipe.untested_warning} />
            </p>
          )}
          {/* Keyed by the amounts on screen: the ticks go when new amounts arrive, not before. */}
          <Ingredients key={`${recipe.slug}-${recipe.factor}`} groups={recipe.groups} />
          <p className="text-[13px] text-faint">Tick ingredients off as you measure them.</p>
          {recipe.sources.length > 0 && <Sources sources={recipe.sources} />}
        </section>

        <section
          id="method"
          aria-labelledby="method-heading"
          className={`${card} flex min-w-0 flex-[999_1_520px] scroll-mt-4 flex-col gap-[18px] sm:px-8`}
        >
          <h2 id="method-heading" className={h2}>
            Method
          </h2>
          <LevelControl
            level={choices.level}
            levels={recipe.levels}
            loading={busy && choices.level !== recipe.level && choices.level !== 'hobbyist' ? choices.level : undefined}
            choose={(level) => choose({ level })}
          />
          {recipe.opening_note && <p className="leading-7">{recipe.opening_note}</p>}
          <Method key={choices.level} steps={recipe.method} />
          {recipe.method_sources.length > 0 && (
            <p className="border-t border-line pt-5 text-sm text-muted">
              <span className="font-semibold text-ink">Sources</span> for the beginner tips:{' '}
              {recipe.method_sources.map((source, i) => (
                <span key={i}>
                  {i > 0 && ', '}
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-accent underline underline-offset-2"
                  >
                    {source.title || hostOf(source.url)}
                  </a>
                </span>
              ))}
            </p>
          )}
        </section>
      </div>
    </article>
  )
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt className="text-[13px] text-faint">{label}</dt>
      <dd className="mt-0.5 font-semibold">{value}</dd>
    </div>
  )
}

function Sources({ sources }: { sources: ReaderRecipe['sources'] }) {
  return (
    <section
      id="sources"
      aria-labelledby="sources-heading"
      className="scroll-mt-4 border-t border-line pt-4 text-sm text-muted"
    >
      <h3 id="sources-heading" className="font-semibold text-ink">
        Sources
      </h3>
      <p className="mt-1">Gram weights marked * were looked up, not weighed by the author.</p>
      <ul className="mt-2 space-y-1">
        {sources.map((s, i) => (
          <li key={i}>
            <span className="text-ink">{s.item}</span>:{' '}
            {s.sources.map((source, j) => (
              <span key={j}>
                {j > 0 && ', '}
                {source.url ? (
                  <a
                    href={source.url}
                    target="_blank"
                    rel="noreferrer"
                    className="text-accent underline underline-offset-2"
                  >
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

// ---------- equipment ----------

// A line drawing for a piece of Equipment, picked by a word in its name; anything else gets a bowl.
const ICONS: [RegExp, ReactNode][] = [
  [
    /\b(saucepans?|pots?|skillets?|frying pans?|woks?|dutch ovens?)\b/i,
    <>
      <path d="M2.5 11h13v5a3 3 0 0 1-3 3h-7a3 3 0 0 1-3-3z" />
      <path d="M15.5 13h6" />
      <path d="M6.5 8c0-1.2 1-1.2 1-2.5M10.5 8c0-1.2 1-1.2 1-2.5" />
    </>,
  ],
  [
    /\b(parchment|paper|foil|liners?|wrap)\b/i,
    <>
      <path d="M6 3h9l4 4v14H6z" />
      <path d="M15 3v4h4" />
      <path d="M9 12h6M9 16h4" />
    </>,
  ],
  [
    /\b(whisks?|mixers?|beaters?)\b/i,
    <>
      <path d="M12 14v7.5" />
      <path d="M12 14c-4 0-5-5-5-8a5 5 0 0 1 10 0c0 3-1 8-5 8z" />
      <path d="M12 14c-1.5 0-2.2-5-2.2-8S10.5 2 12 2s2.2 1 2.2 4-.7 8-2.2 8z" />
    </>,
  ],
  [
    /\b(spatulas?|spoons?|scrapers?)\b/i,
    <>
      <rect x="8" y="2.5" width="8" height="10" rx="3" />
      <path d="M12 12.5v9" />
    </>,
  ],
  [
    /\b(pans?|tins?|dish(es)?|sheets?|trays?|mou?lds?|ramekins?)\b/i,
    <>
      <rect x="3.5" y="5.5" width="17" height="13" rx="2" />
      <rect x="6.5" y="8.5" width="11" height="7" rx="1" />
    </>,
  ],
  [
    /\bthermometers?\b/i,
    <>
      <path d="M12 3a2 2 0 0 0-2 2v9.5a4 4 0 1 0 4 0V5a2 2 0 0 0-2-2z" />
      <path d="M12 9v8" />
    </>,
  ],
]

const BOWL = (
  <>
    <path d="M3 11h18a9 9 0 0 1-18 0z" />
    <path d="M8 20h8" />
  </>
)

function EquipmentIcon({ name }: { name: string }) {
  const drawing = ICONS.find(([words]) => words.test(name))?.[1] ?? BOWL
  return (
    <svg
      aria-hidden="true"
      width="32"
      height="32"
      viewBox="0 0 24 24"
      fill="none"
      className="stroke-ink"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {drawing}
    </svg>
  )
}

// ---------- the Reader's controls ----------

// A row of choices on a soft track, the chosen one raised in white: Batch size and Measurements.
function Segmented<T extends string | number | boolean>({
  label,
  options,
  value,
  choose,
  small = false,
  unavailable,
  noteId,
}: {
  label: string
  options: [T, string][]
  value: T
  choose: (value: T) => void
  small?: boolean
  // Why an option can't be picked, by its value; picking it says why instead.
  unavailable?: (value: T) => string | undefined
  noteId?: string
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={`flex bg-seg ${small ? 'gap-0.5 rounded-[10px] p-[3px]' : 'gap-1 rounded-xl p-1'}`}
    >
      {options.map(([option, text]) => {
        const on = option === value
        const why = unavailable?.(option)
        return (
          <button
            key={String(option)}
            type="button"
            role="radio"
            aria-checked={on}
            aria-disabled={why ? true : undefined}
            aria-label={why ? `${text}, unavailable` : undefined}
            aria-describedby={why ? noteId : undefined}
            title={why}
            onClick={() => choose(option)}
            className={`cursor-pointer border-0 ${small ? 'min-h-8 rounded-lg px-3 text-[13px]' : 'min-h-10 flex-1 rounded-[9px] text-[15px]'} ${
              on
                ? 'bg-card font-semibold text-ink shadow-sm'
                : why
                  ? 'cursor-not-allowed bg-transparent font-medium text-faint/60 line-through decoration-1'
                  : 'bg-transparent font-medium text-muted hover:text-ink'
            }`}
          >
            {text}
          </button>
        )
      })}
    </div>
  )
}

const LEVELS: [Level, string, string][] = [
  ['beginner', 'Beginner', 'Talk me through it, with tips at every step'],
  ['hobbyist', 'Hobbyist', 'Light supervision'],
  ['expert', 'Expert', 'I don’t need instructions, I need a stopwatch'],
]

const DISCLAIMER = 'Rewritten from the Hobbyist version. Amounts, times and temperatures are unchanged.'

// Beginner and Expert are AI rewrites: each says so on its button and above its steps.
function SparkleIcon() {
  return (
    <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="currentColor" className="mt-0.5 shrink-0">
      <path d="M12 2l1.9 5.6L19.5 9.5l-5.6 1.9L12 17l-1.9-5.6L4.5 9.5l5.6-1.9Z M19 15l.9 2.1L22 18l-2.1.9L19 21l-.9-2.1L16 18l2.1-.9Z" />
    </svg>
  )
}

function AiBadge() {
  return (
    <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-tip px-2 py-0.5 text-xs font-semibold text-tip-ink">
      <SparkleIcon />
      AI
    </span>
  )
}

function LevelControl({
  level,
  levels,
  loading,
  choose,
}: {
  level: Level
  levels: Level[]
  // Beginner or Expert while its version is on its way: a spinner on its button and a status line.
  loading?: Level
  choose: (level: Level) => void
}) {
  const offered = LEVELS.filter(([value]) => levels.includes(value))
  return (
    <div className="flex flex-col gap-2.5">
      <div
        role="radiogroup"
        aria-label="Expertise level"
        className={`grid gap-2.5 ${offered.length === 3 ? 'sm:grid-cols-3' : offered.length === 2 ? 'sm:grid-cols-2' : ''}`}
      >
        {offered.map(([value, label, caption]) => {
          const on = value === level
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={label}
              onClick={() => choose(value)}
              className={`flex h-full w-full cursor-pointer flex-col gap-0.5 rounded-[14px] px-4 py-3.5 text-left text-ink ${
                on ? 'border-[1.5px] border-accent bg-card' : 'border border-seg bg-seg hover:border-edge'
              }`}
            >
              <span className="flex items-center gap-2 font-semibold">
                {value === loading ? (
                  <span
                    aria-hidden="true"
                    data-testid="level-spinner"
                    className="inline-block size-4 shrink-0 animate-spin rounded-full border-2 border-line-strong border-t-accent motion-reduce:animate-none"
                  />
                ) : on && (
                  <svg
                    aria-hidden="true"
                    width="16"
                    height="16"
                    viewBox="0 0 24 24"
                    fill="none"
                    className="stroke-accent"
                    strokeWidth="2.5"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  >
                    <path d="m5 12 5 5 9-10" />
                  </svg>
                )}
                {label}
                {value !== 'hobbyist' && <AiBadge />}
              </span>
              <span aria-hidden="true" className="text-sm text-muted">
                {caption}
              </span>
            </button>
          )
        })}
      </div>
      {loading && (
        <p role="status" className="text-sm text-muted">
          Loading the {LEVELS.find(([value]) => value === loading)?.[1]} version…
        </p>
      )}
      {level !== 'hobbyist' && (
        <p className="flex items-start gap-2 rounded-xl bg-tip px-4 py-3 text-sm leading-snug text-tip-ink">
          <SparkleIcon />
          <span>
            <b className="font-semibold">AI-written.</b> {DISCLAIMER}
          </span>
        </p>
      )}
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
  const reasonOf = (f: ScaleChoice['factor']) => {
    const scale = scales.find((s) => s.factor === f)
    return scale && !scale.available ? scale.reason : undefined
  }
  return (
    <div className="relative">
      <Segmented
        label="Batch size"
        options={scales.map((s) => [s.factor, s.label])}
        value={factor as ScaleChoice['factor']}
        unavailable={reasonOf}
        noteId={why ? noteId : undefined}
        choose={(f) => {
          const reason = reasonOf(f)
          if (reason) setWhy(why === reason ? '' : reason)
          else {
            setWhy('')
            choose(f)
          }
        }}
      />
      {why && (
        <p
          id={noteId}
          role="status"
          className="absolute left-0 z-10 mt-2 w-64 rounded-xl bg-ink px-3 py-2 text-xs leading-snug text-page shadow-lg"
        >
          {why}
        </p>
      )}
    </div>
  )
}

// The hero's outlined pills: Keep screen on and Edit.
const pillClass =
  'inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-card px-5 py-3 text-[15px] font-medium text-ink no-underline hover:bg-seg hover:text-ink'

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
  const signedIn = useSyncExternalStore(
    unchanging,
    () => hasAuthorSession(),
    () => false,
  )
  if (!signedIn) return null
  return (
    <Link to={`/admin/edit/${encodeURIComponent(slug)}`} className={pillClass}>
      Edit
    </Link>
  )
}

// Keeps a phone's screen awake while the Reader bakes (Screen Wake Lock API). A lock lapses
// when the page is hidden, so it's taken again when the page comes back.
function KeepScreenOn() {
  const [on, setOn] = useState(false)
  // Not in the server's HTML, like the Edit link.
  const supported = useSyncExternalStore(
    unchanging,
    () => 'wakeLock' in navigator,
    () => false,
  )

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
      className={`${pillClass} ${on ? 'border-accent text-accent' : ''}`}
    >
      <svg
        aria-hidden="true"
        width="16"
        height="16"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        strokeWidth="2"
        strokeLinecap="round"
      >
        <rect x="6" y="2" width="12" height="20" rx="2" />
        <path d="M11 18h2" />
      </svg>
      {on ? 'Screen stays on ✓' : 'Keep screen on'}
    </button>
  )
}

// ---------- ingredients and steps ----------

// Each line with a box the Reader ticks as they measure it; the ticks last until the page changes.
function Ingredients({ groups }: { groups: ReaderRecipe['groups'] }) {
  const [ticked, setTicked] = useState<Set<string>>(() => new Set())
  const toggle = (key: string) =>
    setTicked((now) => {
      const next = new Set(now)
      if (next.has(key)) next.delete(key)
      else next.add(key)
      return next
    })
  return (
    <div className="flex flex-col gap-4">
      {groups.map((group, i) => (
        <div key={i}>
          {group.name && <h3 className="mb-1 text-base font-semibold text-accent">{group.name}</h3>}
          <ul className="border-t border-line">
            {group.lines.map((line, j) => (
              <IngredientLine
                key={j}
                line={line}
                ticked={ticked.has(`${i}.${j}`)}
                onTick={() => toggle(`${i}.${j}`)}
              />
            ))}
          </ul>
        </div>
      ))}
    </div>
  )
}

function IngredientLine({ line, ticked, onTick }: { line: Line; ticked: boolean; onTick: () => void }) {
  return (
    <li className="border-b border-line">
      <label className="flex cursor-pointer items-start gap-3 py-3">
        <input type="checkbox" checked={ticked} onChange={onTick} className="mt-[3px] size-[18px] shrink-0" />
        <span className={ticked ? 'text-done line-through decoration-1' : ''}>
          {line.amount && <strong className="font-semibold tabular-nums">{line.amount}</strong>}
          {line.looked_up && (
            <a
              href="#sources"
              aria-label="Looked up: see Sources"
              className="ml-0.5 text-accent no-underline"
            >
              *
            </a>
          )}{' '}
          {line.item}
          {line.brand && <span className="text-faint"> · {line.brand}</span>}
          {line.prep_note && <span className="text-faint">, {line.prep_note}</span>}
          {line.optional && <span className="text-faint"> (optional)</span>}
          {line.substitution_note && (
            <span className="mt-0.5 block text-xs text-faint">Swap: {line.substitution_note}</span>
          )}
        </span>
      </label>
    </li>
  )
}

// The steps, each with a number the Reader taps when it's done; a new Level starts afresh.
function Method({ steps }: { steps: Step[] }) {
  const [done, setDone] = useState<Set<number>>(() => new Set())
  const toggle = (n: number) =>
    setDone((now) => {
      const next = new Set(now)
      if (next.has(n)) next.delete(n)
      else next.add(n)
      return next
    })
  return (
    <>
      <p className="text-sm text-faint">Tap a number when you finish a step.</p>
      <ol className="flex flex-col">
        {steps.map((step) => (
          <li key={step.number}>
            <StepRow step={step} done={done.has(step.number)} onToggle={() => toggle(step.number)} />
          </li>
        ))}
      </ol>
    </>
  )
}

function StepRow({ step, done, onToggle }: { step: Step; done: boolean; onToggle: () => void }) {
  return (
    <article
      aria-label={`Step ${step.number}`}
      className="flex gap-4 border-t border-line py-5 sm:gap-[18px]"
    >
      <button
        type="button"
        aria-pressed={done}
        aria-label={`Mark step ${step.number} ${done ? 'not done' : 'done'}`}
        onClick={onToggle}
        className={`flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full font-display text-base font-bold ${
          done
            ? 'border-0 bg-accent text-on-accent'
            : 'border-[1.5px] border-edge bg-card text-ink hover:border-accent'
        }`}
      >
        {done ? (
          <svg
            aria-hidden="true"
            width="18"
            height="18"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          >
            <path d="m5 12 5 5 9-10" />
          </svg>
        ) : (
          step.number
        )}
      </button>
      <div className={`flex min-w-0 flex-col gap-2.5 pt-2 transition-colors ${done ? 'text-done' : ''}`}>
        {step.needs.length > 0 && (
          <ul aria-label="You’ll need" className="flex flex-wrap gap-1.5">
            {step.needs.map((need, i) => (
              <li key={i} className="rounded-full border border-tile-line bg-tile px-3 py-0.5 text-base">
                <span className="font-semibold">{need.amount}</span> {need.item}
              </li>
            ))}
          </ul>
        )}
        <p className="text-[17px] leading-[1.6]">
          <StepText parts={step.parts} />
        </p>
        {step.substeps.length > 0 && (
          <ol className="space-y-2 border-l-2 border-line pl-4">
            {step.substeps.map((sub) => (
              <li key={sub.number} className="leading-7">
                <span className="mr-1.5 text-faint tabular-nums">{sub.number}</span>
                <StepText parts={sub.parts} />
              </li>
            ))}
          </ol>
        )}
      </div>
    </article>
  )
}

// Ingredients and ingredient groups ("the espresso mixture") are underlined in sage;
// temperatures and times stand out in bold.
function StepText({ parts }: { parts: Part[] }) {
  return parts.map((part, i) =>
    part.kind === 'temperature' || part.kind === 'duration' ? (
      <strong key={i} className="font-semibold">
        {part.text}
      </strong>
    ) : part.kind === 'ingredient' || part.kind === 'group' ? (
      <mark
        key={i}
        className="bg-transparent text-inherit underline decoration-ul decoration-2 underline-offset-[5px]"
      >
        {part.text}
      </mark>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}
