import { Listbox, ListboxButton, ListboxOption, ListboxOptions } from '@headlessui/react'
import { readerCardClass } from '../surfaces'
import { createContext, useCallback, useContext, useEffect, useState, useSyncExternalStore, type ReactNode } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { hasAuthorSession, SIGNED_OUT_EVENT } from '../account'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'
import { EquipmentIcon } from './equipmentIcons'
import { InitialRecipe } from './initialRecipe'
import { ClockIcon } from './ClockIcon'
import { ChatLauncher } from './chat/ChatLauncher'
import { useChatPage, type ChatPageState } from './chat/chatPage'
import { Changed, Removed, Runs, SrMark } from './chat/marks'
import { chipClass, lineClass, markAttribute, tileBoxClass, tileClass, tileLabelClass } from './chat/markClasses'
import { PageBars } from './chat/PageBars'
import { RewriteBar } from './chat/RewriteBar'
import { rewriteLevel, type RewriteOutcome } from './chat/rewrite'
import type { ChatSummary, OutsideTurn } from './chat/useRecipeChat'
import { TimerBar, TimerPill } from './Timers'
import { getAwake, setAwake, subscribeAwake } from './timerStore'
import { limitedMessage } from './limited'
import { chooseTextSize, useTextSize, type TextSize } from './textSize'
import {
  DEFAULT_CHOICES,
  LEVELS,
  choicesQuery,
  fetchRecipe,
  type ChatMark,
  type Choices,
  type Level,
  type MarkedLine,
  type MarkedNeed,
  type MarkedPart,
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
  // The Expertise Level is in the address (?level=beginner), so a link can open one. The
  // server renders the default page, so the Level from the address applies after the first paint.
  const [search, setSearch] = useSearchParams()
  const levelInAddress = search.get('level')
  // It follows the address too when a link (the tour's) changes it on the same page.
  useEffect(() => {
    if (isLevel(levelInAddress)) {
      // The address is outside React; this follows it, like the server's page does.
      // eslint-disable-next-line react/set-state-in-effect
      setChoices((now) => (now.level === levelInAddress ? now : { ...now, level: levelInAddress }))
    }
  }, [levelInAddress])
  // Every recipe address carries its Level: a plain link becomes ?level=hobbyist in the address bar,
  // with no reload and no history entry. The canonical address the server writes in the head (share.py) stays plain.
  useEffect(() => {
    if (!isLevel(levelInAddress)) {
      setSearch(
        (now) => {
          const query = new URLSearchParams(now)
          query.set('level', DEFAULT_CHOICES.level)
          return query
        },
        { replace: true },
      )
    }
  }, [levelInAddress, setSearch])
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

  // Once a page is on screen, the other Expertise Levels it offers load quietly at the same
  // scale and grams, so picking Beginner or Expert is instant. A failure is forgotten: picking
  // that Level then asks again, with the spinner.
  const levels = wanted?.kind === 'found' ? wanted.recipe.levels : undefined
  useEffect(() => {
    if (!levels) return
    const controller = new AbortController()
    for (const level of levels) {
      const other = { ...choices, level }
      const otherKey = choicesQuery(other)
      if (otherKey === key || pages[otherKey]) continue
      fetchRecipe(slug, other, controller.signal)
        .then((result) => {
          if (result.kind === 'found') setPages((now) => (now[otherKey] ? now : { ...now, [otherKey]: result }))
        })
        .catch(() => {})
    }
    return () => controller.abort()
    // Once per page shown: choices and key change together with levels' page.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slug, key, levels])

  const shownKey = wanted?.kind === 'found' || key === '' ? key : lastKey
  const shown = shownKey === undefined ? undefined : pages[shownKey]
  const switchFailed = key !== shownKey && wanted?.kind === 'failed'
  // After a failed switch the controls show the choices on screen.
  const showing = switchFailed && shown?.kind === 'found' ? choicesOf(shown.recipe) : choices

  // Every recipe address carries its Level.
  const putLevelInAddress = useCallback(
    (level: Level) =>
      setSearch(
        (now) => {
          const query = new URLSearchParams(now)
          query.set('level', level)
          return query
        },
        { replace: true },
      ),
    [setSearch],
  )

  const choose = (next: Partial<Choices>) => {
    const nextKey = choicesQuery({ ...showing, ...next })
    // Asking again for a choice that failed tries it again.
    if (pages[nextKey]?.kind === 'failed') {
      setPages(({ [nextKey]: _failed, ...rest }) => rest)
    }
    setChoices({ ...showing, ...next })
    if (next.level) putLevelInAddress(next.level)
  }

  // Recipe chat (spec-reader-chat §3.4, §3.10): after hydration a chat with edits shows its own
  // page, "With my changes" or its Original, in place of the live one.
  const flipTo = useCallback(
    (level: Level) => {
      setChoices((now) => (now.level === level ? now : { ...now, level }))
      putLevelInAddress(level)
    },
    [putLevelInAddress],
  )
  const chat = useChatPage(slug, choices, flipTo)
  const chatPage = chat.page
  // After a failed switch the controls show the chat page on screen, as the live page's do.
  const chatShowing = chat.shownChoices ?? choices
  const chooseInChat = (next: Partial<Choices>) => {
    const target = { ...chatShowing, ...next }
    chat.retry(target)
    setChoices(target)
    if (next.level) putLevelInAddress(next.level)
  }

  const title = shown?.kind === 'found' ? shown.recipe.title : ''
  useEffect(() => {
    if (!title) return
    const before = document.title
    // As the server fills it in for link previews and search engines (spec §11).
    document.title = `${title} · Sift & Serve · Nishant Sinha`
    return () => {
      document.title = before
    }
  }, [title])

  return (
    <RecipeView
      loaded={chatPage ? { kind: 'found', recipe: chatPage } : shown}
      choices={chat.hasEdits ? chatShowing : showing}
      busy={chat.hasEdits ? chat.busy : wanted === undefined}
      switchFailed={chat.hasEdits ? chat.switchFailed : switchFailed}
      switchLimited={!chat.hasEdits && switchFailed ? wanted.limited : undefined}
      onChoose={chat.hasEdits ? chooseInChat : choose}
      chat={chat}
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
  /** Recipe chat's side of the page: the toggle, the marks' view and the bars. */
  chat?: ChatPageState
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
  chat,
}: RecipeViewProps) {
  if (loaded?.kind === 'missing') return <RecipeNotFound />
  return (
    <ReaderFrame>
      {loaded === undefined && <p className="py-10 text-muted">Loading…</p>}
      {loaded?.kind === 'failed' && (
        <p role="alert" className="py-10">
          {loaded.limited ?? 'This Recipe couldn’t be loaded. Please try again in a moment.'}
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
          chat={chat}
        />
      )}
    </ReaderFrame>
  )
}

// Whether Recipe chat's panel is docked open beside the page (spec-reader-chat §3.1): the page
// then narrows by the panel's 360 px and stays usable.
const ChatDock = createContext<(docked: boolean) => void>(() => {})

// The page's header, its width and its footer.
function ReaderFrame({ children }: { children: ReactNode }) {
  const { slug } = useParams()
  const [docked, setDocked] = useState(false)
  return (
    <div className={`flex min-h-screen flex-col bg-page text-ink ${docked ? 'pr-[360px]' : ''}`}>
      <SiteHeader />
      <main className="mx-auto w-full max-w-[1120px] flex-1 px-4 pb-20 sm:px-6">
        <ChatDock.Provider value={setDocked}>{children}</ChatDock.Provider>
      </main>
      <SiteFooter
        link={
          <Link to="/" className={footerLinkClass}>
            More Recipes
          </Link>
        }
      />
      {/* After the footer, so its spacer lets the footer scroll clear of the bar. */}
      <TimerBar slug={slug} />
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
        <p className="mt-3 text-muted">There’s no published Recipe at this address.</p>
        <Link
          to="/"
          className="mt-4 inline-block font-semibold text-accent no-underline hover:text-accent-hover"
        >
          All Recipes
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
  chat?: ChatPageState
}

// The page's white boxes.
const card = readerCardClass
const h2 = 'font-display text-section font-bold'

function Recipe({ recipe, choices, busy, switchFailed, switchLimited, choose, chat }: RecipeProps) {
  const textSize = useTextSize()
  const setDocked = useContext(ChatDock)
  // Recipe chat: the bars' "Open the chat", a fresh panel after "Start over on the updated
  // recipe", the panel's limits for the Level rewrite bar, and a rewrite's counts for the panel.
  const [openRequest, setOpenRequest] = useState(0)
  const [resetKey, setResetKey] = useState(0)
  const [chatSummary, setChatSummary] = useState<ChatSummary>()
  const [outside, setOutside] = useState<OutsideTurn>()
  const openChat = () => setOpenRequest((n) => n + 1)
  const startOverUpdated = () => {
    if (!chat) return
    chat
      .startOver()
      .then(() => {
        setResetKey((n) => n + 1)
        openChat()
      })
      .catch(() => {
        // Nothing cleared: the bar stays, so it can be pressed again.
      })
  }
  // "With my changes" is on screen: the marks show, and the Method's timers are the chat's own.
  const withChanges = chat?.page !== undefined && chat.pageView === 'changed'
  const equipmentChat = (recipe as { equipment_chat?: (ChatMark | null)[] }).equipment_chat
  // The Level rewrite bar (§3.7): at a Level with none of the chat's Step changes, or stale ones.
  const shownState = withChanges ? chat?.levelState(recipe.level) : undefined
  const rewriteBar = shownState === 'none' || shownState === 'stale'
  const rewrite = async (): Promise<RewriteOutcome> => {
    if (!chat) return { kind: 'failed' }
    const outcome = await rewriteLevel(recipe.slug, recipe.level, recipe.factor, chat.source?.kind === 'signed-in')
    if (outcome.kind !== 'limit') setOutside((now) => ({ n: (now?.n ?? 0) + 1, counts: outcome.counts }))
    if (outcome.kind === 'done') chat.refresh()
    return outcome
  }
  return (
    <article aria-busy={busy}>
      <nav aria-label="Breadcrumb" className="pt-6 pb-2 text-small">
        <Link to="/" className="text-muted no-underline hover:text-ink">
          ← All Recipes
        </Link>
      </nav>

      {chat && (
        <PageBars
          returning={chat.returning}
          republishedOn={chat.republishedOn}
          onOpenChat={openChat}
          onStartOver={startOverUpdated}
        />
      )}

      <header
        className={`grid items-center gap-8 pt-4 pb-10 lg:gap-12 ${recipe.photo ? 'md:grid-cols-2' : ''}`}
      >
        <div className="flex max-w-[640px] flex-col gap-5">
          <h1 className="font-display text-display leading-[1.08] font-bold tracking-[-0.02em]">
            {recipe.title}
          </h1>
          {recipe.byline && <p className="text-small font-medium text-muted">By {recipe.byline}</p>}
          {recipe.headnote && <p className="text-lead text-muted">{recipe.headnote}</p>}
          {(recipe.category || recipe.time) && (
            <dl className="flex flex-wrap items-center gap-x-6 gap-y-3 border-y border-line py-4 sm:grid sm:grid-cols-3">
              {recipe.category && (
                <div className="flex items-baseline gap-2 sm:block">
                  <dt className="text-fact-label text-faint">Category</dt>
                  <dd className="text-fact-value font-semibold sm:mt-0.5">
                    <Link
                      to={{ pathname: '/', search: `?${new URLSearchParams({ category: recipe.category })}` }}
                      className="text-accent underline decoration-line-strong underline-offset-[3px] hover:decoration-accent"
                    >
                      {recipe.category}
                    </Link>
                  </dd>
                </div>
              )}
              {recipe.time && (
                <div className="flex items-center gap-2 sm:col-span-2">
                  <dt>
                    <ClockIcon />
                    <span className="sr-only">Time</span>
                  </dt>
                  <dd className="text-fact-value font-semibold">{recipe.time}</dd>
                </div>
              )}
            </dl>
          )}
          <div className="flex flex-wrap gap-3">
            <a
              href="#method"
              className="inline-flex min-h-11 items-center rounded-full bg-accent px-[22px] py-3 text-control font-semibold text-on-accent no-underline hover:bg-accent-hover hover:text-on-accent"
            >
              Jump to method
            </a>
            <KeepScreenOn />
            <AuthorEdit slug={recipe.slug} />
          </div>
        </div>
        {/* The 1600 px photo, from this site's /recipes/photos/ (spec §9), as a rounded square.
            Photos are stored square; object-cover fills the square with an older, non-square
            one too, cropped to its middle. */}
        {recipe.photo && (
          <img
            src={recipe.photo.large}
            alt={recipe.title}
            fetchPriority="high"
            className="block aspect-square w-full rounded-card bg-photo object-cover"
          />
        )}
      </header>

      {switchFailed && (
        <p
          role="alert"
          className="mb-6 rounded-2xl border border-warn-line bg-warn-soft px-4 py-3 text-small text-warn"
        >
          {switchLimited ?? 'That Level couldn’t be loaded. Try again in a moment.'}
        </p>
      )}

      {recipe.equipment.length > 0 && (
        <section aria-labelledby="equipment" className={`${card} mb-8 sm:mb-12`}>
          <h2 id="equipment" className="mb-4 font-display text-heading font-bold">
            Special Equipment
          </h2>
          <ul aria-label="Special Equipment" className="flex flex-wrap gap-x-5 gap-y-4">
            {recipe.equipment.map((name, i) => {
              const mark = equipmentChat?.[i]
              return (
                <li
                  key={i}
                  {...markAttribute(mark)}
                  className={`flex w-[92px] flex-col items-center gap-2 text-center text-caption leading-[1.35] ${tileClass(mark)}`}
                >
                  <span className={`flex size-16 items-center justify-center rounded-2xl border ${tileBoxClass(mark)}`}>
                    <EquipmentIcon name={name} />
                  </span>
                  <span className={tileLabelClass(mark)}>
                    <SrMark mark={mark} />
                    {name}
                  </span>
                </li>
              )
            })}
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
          {chat?.hasEdits && (
            <div className="flex flex-wrap items-center justify-between gap-3">
              <span className="text-setting text-muted">Recipe</span>
              <Segmented
                label="Recipe"
                small
                options={[
                  ['original', 'Original'],
                  [
                    'changed',
                    <span key="changed" className="inline-flex items-center gap-1.5">
                      With my changes
                      <span aria-hidden="true" className="size-2 rounded-full bg-sage" />
                    </span>,
                  ],
                ]}
                value={chat.view}
                choose={chat.setView}
              />
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span className="text-setting text-muted">Measurements</span>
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
            <p role="status" className="rounded-xl bg-warn-soft px-4 py-3 text-small text-warn">
              <FirstSentenceBold text={recipe.untested_warning} />
            </p>
          )}
          <TextSizeControl size={textSize} choose={chooseTextSize} />
          {/* Keyed by the amounts on screen: the ticks go when new amounts arrive, not before. */}
          <p className="text-small text-faint">Tap an ingredient to cross it off.</p>
          <Ingredients key={`${recipe.slug}-${recipe.factor}`} groups={recipe.groups} size={textSize} />
          <p className="text-caption text-faint">Tick ingredients off as you measure them.</p>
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
          {recipe.opening_note && <p className={`leading-7 ${LINE_TEXT[textSize]}`}>{recipe.opening_note}</p>}
          {rewriteBar && (
            <RewriteBar
              key={`rewrite-${recipe.level}`}
              level={LEVELS.find(([value]) => value === recipe.level)?.[1] ?? recipe.level}
              limited={chatSummary?.limited ?? false}
              busy={chatSummary?.busy ?? false}
              run={rewrite}
            />
          )}
          <Method key={choices.level} steps={recipe.method} size={textSize} timerKey={`${recipe.slug}${withChanges ? '~chat' : ''}#${recipe.level}`} slug={recipe.slug} title={recipe.title} />
          {recipe.method_sources.length > 0 && (
            <p className="border-t border-line pt-5 text-small text-muted">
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
      {/* Recipe chat: nothing in the server's HTML; after hydration, only while chat is on. */}
      <ChatLauncher
        recipe={recipe}
        level={recipe.level}
        factor={recipe.factor}
        switchScale={(factor) => choose({ factor })}
        onDockedChange={setDocked}
        onChatChanged={chat?.refresh}
        openRequest={openRequest}
        resetKey={resetKey}
        onSummary={setChatSummary}
        outside={outside}
      />
    </article>
  )
}


function Sources({ sources }: { sources: ReaderRecipe['sources'] }) {
  return (
    <section
      id="sources"
      aria-labelledby="sources-heading"
      className="scroll-mt-4 border-t border-line pt-4 text-small text-muted"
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

// ---------- the Reader's controls ----------

// A row of choices on a soft track, the chosen one raised in white: Measurements. The Demo's
// chat graphic draws the Recipe toggle with it too.
export function Segmented<T extends string | number | boolean>({
  label,
  options,
  value,
  choose,
  small = false,
}: {
  label: string
  options: [T, ReactNode][]
  value: T
  choose: (value: T) => void
  small?: boolean
}) {
  return (
    <div
      role="radiogroup"
      aria-label={label}
      className={`flex bg-seg ${small ? 'gap-0.5 rounded-field p-[3px]' : 'gap-1 rounded-xl p-1'}`}
    >
      {options.map(([option, text]) => {
        const on = option === value
        return (
          <button
            key={String(option)}
            type="button"
            role="radio"
            aria-checked={on}
            onClick={() => choose(option)}
            className={`cursor-pointer border-0 ${small ? 'min-h-8 rounded-lg px-5 text-caption sm:px-3' : 'min-h-10 flex-1 rounded-field text-control'} ${
              on ? 'bg-card font-semibold text-ink shadow-sm' : 'bg-transparent font-medium text-muted hover:text-ink'
            }`}
          >
            {text}
          </button>
        )
      })}
    </div>
  )
}

const DISCLAIMER = 'Rewritten from the Hobbyist Method. Amounts, times and temperatures are unchanged.'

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
    <span className="ml-auto inline-flex items-center gap-1 rounded-full bg-tip px-2 py-0.5 text-fine font-semibold text-tip-ink">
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
  // Beginner or Expert while its Method is on its way: a spinner on its button and a status line.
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
              className={`flex h-full w-full cursor-pointer flex-col gap-0.5 rounded-chip px-4 py-3.5 text-left text-body text-ink ${
                on ? 'border-[1.5px] border-accent bg-card' : 'border border-level-edge bg-accent-soft hover:border-accent'
              }`}
            >
              <span className="flex items-center gap-2 font-semibold">
                {value === loading ? (
                  <span
                    aria-hidden="true"
                    data-testid="level-spinner"
                    className="inline-block size-4 shrink-0 animate-spin rounded-full border-2 border-line-strong border-t-accent"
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
              <span aria-hidden="true" className="text-small text-muted">
                {caption}
              </span>
            </button>
          )
        })}
      </div>
      {loading && (
        <p role="status" className="text-small text-muted">
          Loading the {LEVELS.find(([value]) => value === loading)?.[1]} Method…
        </p>
      )}
      {level !== 'hobbyist' && (
        <p className="flex items-start gap-2 rounded-xl bg-tip px-4 py-3 text-small leading-snug text-tip-ink">
          <SparkleIcon />
          <span>
            <b className="font-semibold">AI-written.</b> {DISCLAIMER}
          </span>
        </p>
      )}
    </div>
  )
}

// The batch size as a dropdown (Headless UI's Listbox): the button says what the batch makes
// ("1× · 16 brownies"), and each choice adds its pan and bake time, or why it's unavailable
// (spec §5).
function ScaleControl({
  scales,
  factor,
  choose,
}: {
  scales: ScaleChoice[]
  factor: number
  choose: (factor: ScaleChoice['factor']) => void
}) {
  // "1 · 16 brownies": the server's label without its ×.
  const summary = (s: ScaleChoice) => [s.label.replace('×', ''), s.makes].filter(Boolean).join(' · ')
  const current = scales.find((s) => s.factor === factor)
  return (
    <Listbox
      as="div"
      className="relative"
      value={factor as ScaleChoice['factor']}
      onChange={(next: ScaleChoice['factor']) => {
        if (next !== factor) choose(next)
      }}
    >
      {/* A fixed id: Headless UI's own comes from useId, which differs between the server's tree
          and the browser's (render.tsx vs App), and would break hydration. */}
      <ListboxButton
        id="batch-size"
        className="flex min-h-11 w-full cursor-pointer items-center justify-between gap-3 rounded-xl border border-line-strong bg-card px-3.5 py-2 text-left text-ink hover:border-edge">
        <span className="flex flex-col">
          <span className="text-setting-label text-faint">Batch size</span>
          <span className="text-setting-value font-semibold">{current ? summary(current) : ''}</span>
        </span>
        <svg aria-hidden="true" width="14" height="14" viewBox="0 0 24 24" fill="none" className="shrink-0 stroke-faint" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
          <path d="m6 9 6 6 6-6" />
        </svg>
      </ListboxButton>
      {/* Named by its button: "Batch size" and the current choice. */}
      <ListboxOptions
        className="absolute inset-x-0 z-10 mt-1.5 flex flex-col gap-0.5 rounded-xl border border-line-strong bg-card p-1 shadow-lg focus:outline-none"
      >
        {scales.map((s) => {
          const on = s.factor === factor
          const detail = s.available ? [s.pan, s.bake_time].filter(Boolean).join(' · ') : s.reason
          return (
            <ListboxOption
              key={s.factor}
              value={s.factor}
              disabled={!s.available}
              className={`flex min-h-11 items-center justify-between gap-3 rounded-lg px-3 py-2 text-left ${
                s.available
                  ? `cursor-pointer text-ink ${on ? 'bg-accent-soft' : 'bg-transparent hover:bg-seg data-focus:bg-seg'}`
                  : 'cursor-not-allowed bg-transparent text-faint/70'
              }`}
            >
              <span className="flex flex-col">
                <span className="text-control font-semibold">{summary(s)}</span>
                {detail && <span className="text-caption text-faint">{detail}</span>}
              </span>
              {on && (
                <svg aria-hidden="true" width="16" height="16" viewBox="0 0 24 24" fill="none" className="shrink-0 stroke-accent" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round">
                  <path d="m5 12 5 5 9-10" />
                </svg>
              )}
            </ListboxOption>
          )
        })}
      </ListboxOptions>
    </Listbox>
  )
}

const TEXT_SIZES: [TextSize, string, string][] = [
  [0, 'Small text', 'text-picker-s'],
  [1, 'Medium text', 'text-picker-m'],
  [2, 'Large text', 'text-picker-l'],
]

// Phones only: three A's, each drawn at its size, set the text of Ingredients and the Method.
function TextSizeControl({ size, choose }: { size: TextSize; choose: (size: TextSize) => void }) {
  return (
    <div className="flex items-center justify-between gap-3 sm:hidden">
      <span className="text-setting text-muted">Text size</span>
      <div role="radiogroup" aria-label="Text size" className="flex gap-0.5 rounded-xl bg-seg p-[3px]">
        {TEXT_SIZES.map(([value, label, letter]) => {
          const on = value === size
          return (
            <button
              key={value}
              type="button"
              role="radio"
              aria-checked={on}
              aria-label={label}
              onClick={() => choose(value)}
              className={`flex size-11 cursor-pointer items-center justify-center rounded-field border-0 font-semibold ${letter} ${
                on ? 'bg-card text-ink shadow-sm' : 'bg-transparent text-muted'
              }`}
            >
              A
            </button>
          )
        })}
      </div>
    </div>
  )
}

// The hero's outlined pills: Keep screen on and Edit.
const pillClass =
  'inline-flex min-h-11 cursor-pointer items-center gap-2 rounded-full border border-line-strong bg-card px-5 py-3 text-control font-medium text-ink no-underline hover:bg-seg hover:text-ink'

// For a browser fact read once, with a different answer on the server (useSyncExternalStore).
const unchanging = () => () => {}

// "Edit", only for the Recipe's Author or the Admin (spec §8): opens the Publishing flow at
// Review for this Recipe's pending changes. Readers never see it.
function AuthorEdit({ slug }: { slug: string }) {
  // Never in the server's HTML (it can't know), so hydration matches; shown once the API agrees.
  const [editable, setEditable] = useState<string | null>(null)

  useEffect(() => {
    // Readers have no session, so they never load supabase-js or ask.
    if (!hasAuthorSession()) return
    let cancelled = false
    // Signing out in the header keeps the Reader on this page: Edit goes.
    const signedOut = () => setEditable(null)
    window.addEventListener(SIGNED_OUT_EVENT, signedOut)
    canEdit(slug)
      .then((yes) => {
        if (!cancelled && yes) setEditable(slug)
      })
      .catch(() => {
        // Not shown: the Kitchen is still a click away in the header.
      })
    return () => {
      cancelled = true
      window.removeEventListener(SIGNED_OUT_EVENT, signedOut)
    }
  }, [slug])

  if (editable !== slug) return null
  return (
    <Link to={`/kitchen/edit/${encodeURIComponent(slug)}`} className={pillClass}>
      Edit
    </Link>
  )
}

// 200 for the Recipe's Author and the Admin; 404 for another Author or a missing slug.
async function canEdit(slug: string): Promise<boolean> {
  const [{ getSupabase }, { adminFetch }] = await Promise.all([import('../admin/supabase'), import('../admin/adminApi')])
  const supabase = await getSupabase()
  const response = await adminFetch(supabase, `/slugs/${encodeURIComponent(slug)}`)
  if (!response.ok) return false
  const answer = (await response.json()) as { editable?: boolean }
  return answer.editable === true
}

// Keeps a phone's screen awake while the Reader bakes (Screen Wake Lock API; the lock itself is
// taken in Timers.tsx, useWakeLock). Starting a step timer turns it on too, as a timer rings only
// while the page is open.
function KeepScreenOn() {
  const on = useSyncExternalStore(subscribeAwake, getAwake, () => false)
  const setOn = setAwake
  // Not in the server's HTML, like the Edit link.
  const supported = useSyncExternalStore(
    unchanging,
    () => 'wakeLock' in navigator,
    () => false,
  )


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

// Ingredients and steps at the Reader's text size on a phone (Small, Medium, Large); from `sm`
// up they keep one size (steps 15 px; their "You'll need" pills and substeps 14 px). Literal class names, so Tailwind finds them.
const LINE_TEXT: Record<TextSize, string> = { 0: 'text-body', 1: 'text-body-lg', 2: 'text-base' }
const STEP_TEXT: Record<TextSize, string> = {
  0: 'text-read-s',
  1: 'text-read-m',
  2: 'text-read-l',
}

// Each line with a box the Reader ticks as they measure it; the ticks last until the page changes.
function Ingredients({ groups, size }: { groups: { name: string; lines: MarkedLine[] }[]; size: TextSize }) {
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
          {group.name && <h3 className={`mb-1 font-semibold text-accent ${LINE_TEXT[size]}`}>{group.name}</h3>}
          <ul className={`border-t border-line ${LINE_TEXT[size]}`}>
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

// A line Recipe chat added is sage whole, a changed one has its changed runs in sage, and a
// removed one stays in place, struck through (spec-reader-chat §3.5).
function IngredientLine({ line, ticked, onTick }: { line: MarkedLine; ticked: boolean; onTick: () => void }) {
  const mark = line.chat
  const marks = mark === 'changed' ? line.marks : null
  return (
    <li {...markAttribute(mark)}>
      <label className="flex cursor-pointer items-start gap-3 py-2">
        <input type="checkbox" checked={ticked} onChange={onTick} className="mt-[3px] size-[18px] shrink-0" />
        <span className={ticked ? 'text-done line-through decoration-1' : lineClass(mark)}>
          <SrMark mark={mark} />
          {line.amount && (
            <strong className="font-semibold tabular-nums">
              {marks ? <Runs parts={marks.amount} bold /> : line.amount}
            </strong>
          )}
          {line.looked_up && (
            <a
              href="#sources"
              aria-label="Looked up: see Sources"
              className="ml-0.5 text-accent no-underline"
            >
              *
            </a>
          )}{' '}
          {marks ? <Runs parts={marks.item} /> : line.item}
          {line.brand && <span className="text-faint"> · {line.brand}</span>}
          {line.prep_note && (
            <span className="text-faint">, {marks ? <Runs parts={marks.prep_note} /> : line.prep_note}</span>
          )}
          {line.optional && <span className="text-faint"> (optional)</span>}
          {line.substitution_note && (
            <span className="mt-0.5 block text-fine text-faint">Swap: {line.substitution_note}</span>
          )}
        </span>
      </label>
    </li>
  )
}

// The steps, each one the Reader taps when it's done; a new Level starts afresh.
// `timerKey` names this Recipe and Level for the steps' timers; `slug` groups them in the bar.
function Method({
  steps,
  size,
  timerKey,
  slug,
  title,
}: {
  steps: Step[]
  size: TextSize
  timerKey: string
  slug: string
  title: string
}) {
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
      <p className="text-small text-faint">Tap a step to cross it off.</p>
      <ol className="flex flex-col">
        {steps.map((step) => (
          <li key={step.number}>
            <StepRow
              step={step}
              size={size}
              done={done.has(step.number)}
              onToggle={() => toggle(step.number)}
              timers={{ key: timerKey, slug, title }}
            />
          </li>
        ))}
      </ol>
    </>
  )
}

// A tap anywhere on the step marks it done, except on its ingredient chips or while text is
// selected; the number is the button keyboards and screen readers use.
type TimerPlace = { key: string; slug: string; title: string }

function StepRow({
  step,
  size,
  done,
  onToggle,
  timers,
}: {
  step: Step
  size: TextSize
  done: boolean
  onToggle: () => void
  timers: TimerPlace
}) {
  return (
    <article
      aria-label={`Step ${step.number}`}
      onClick={() => {
        if (!globalThis.getSelection?.()?.toString()) onToggle()
      }}
      className="flex cursor-pointer gap-4 border-t border-line py-5 sm:gap-[18px]"
    >
      <button
        type="button"
        aria-pressed={done}
        aria-label={`Mark step ${step.number} ${done ? 'not done' : 'done'}`}
        onClick={(event) => {
          event.stopPropagation()
          onToggle()
        }}
        className={`flex size-11 shrink-0 cursor-pointer items-center justify-center rounded-full font-display text-body font-bold ${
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
          <ul
            aria-label="You’ll need"
            onClick={(event) => event.stopPropagation()}
            className="flex cursor-default flex-wrap gap-1.5"
          >
            {step.needs.map((need: MarkedNeed, i) => (
              <li
                key={i}
                {...markAttribute(need.chat)}
                className={`rounded-full border ${chipClass(need.chat)} px-3 py-0.5 ${LINE_TEXT[size]} sm:text-step-small`}
              >
                <SrMark mark={need.chat} />
                <span className="font-semibold">{need.amount}</span> {need.item}
              </li>
            ))}
          </ul>
        )}
        <p className={`leading-[1.6] ${STEP_TEXT[size]}`}>
          <StepText parts={step.parts} step={String(step.number)} timers={timers} />
        </p>
        {step.substeps.length > 0 && (
          <ol className={`space-y-2 border-l-2 border-line pl-4 ${LINE_TEXT[size]} sm:text-step-small`}>
            {step.substeps.map((sub) => (
              <li key={sub.number} className="leading-7">
                <span className="mr-1.5 text-faint tabular-nums">{sub.number}</span>
                <StepText parts={sub.parts} step={sub.number} timers={timers} />
              </li>
            ))}
          </ol>
        )}
      </div>
    </article>
  )
}

// Temperatures and times stand out in bold; ingredients read as plain text (the chips above the
// step list them, with amounts). A time that is a wait is a pill that starts its timer. Under
// "With my changes" a Part the API marked `changed` is sage, and one marked `removed` (a dropped
// line or Equipment item, by its Original label) is struck through (spec-reader-chat §3.5).
function StepText({ parts, step, timers }: { parts: MarkedPart[]; step: string; timers: TimerPlace }) {
  return parts.map((part, i) =>
    part.removed ? (
      <Removed key={i}>{part.text}</Removed>
    ) : part.timer ? (
      <TimerPill
        key={i}
        part={{ ...part, timer: part.timer }}
        id={`${timers.key}/${step}/${i}`}
        slug={timers.slug}
        title={timers.title}
        step={step}
        changed={part.changed === true}
      />
    ) : part.kind === 'temperature' || part.kind === 'duration' ? (
      <strong key={i} className="font-semibold">
        {part.changed ? <Changed bold>{part.text}</Changed> : part.text}
      </strong>
    ) : part.changed ? (
      <Changed key={i}>{part.text}</Changed>
    ) : (
      <span key={i}>{part.text}</span>
    ),
  )
}

function isLevel(value: string | null): value is Level {
  return value === 'beginner' || value === 'hobbyist' || value === 'expert'
}
