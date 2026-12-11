import { useEffect, useState } from 'react'
import { TimerBar } from './Timers'
import { Link, useSearchParams } from 'react-router'
import { footerLinkClass, SiteFooter, SiteHeader } from '../SiteChrome'
import { limitedMessage } from './limited'
import { categoryChips, fetchRecipeCards, matchesSearch, shownCards, type RecipeCard, type Sort } from './home'
import { ClockIcon } from './ClockIcon'

// The Reader's home page, /recipes (spec §8 Home page; Claude Design, "Home · laptop"): a hero
// with a search box, then a photo grid of published Recipes, newest first or A to Z, with
// Category chips. The search, Category and order live in the address, so Back from a recipe
// returns to the same view.
//
// HomePage loads the cards and keeps the search, Category and order in the address; HomeView
// draws the page from them alone, so it renders anywhere (a design tool, a test) with sample cards.

export type HomeState = { kind: 'loading' } | { kind: 'found'; cards: RecipeCard[] } | { kind: 'failed'; limited?: string }

export function HomePage() {
  const [state, setState] = useState<HomeState>({ kind: 'loading' })
  const [params, setParams] = useSearchParams()

  useEffect(() => {
    const controller = new AbortController()
    fetchRecipeCards(controller.signal)
      .then((cards) => setState({ kind: 'found', cards }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ kind: 'failed', limited: limitedMessage(error) })
      })
    return () => controller.abort()
  }, [])

  const choose = (name: Choice, value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (value) next.set(name, value)
        else next.delete(name)
        return next
      },
      { replace: true },
    )

  return (
    <HomeView
      state={state}
      search={params.get('q') ?? ''}
      category={params.get('category') ?? ''}
      sort={params.get('sort') === 'az' ? 'az' : 'newest'}
      onChoose={choose}
    />
  )
}

/** What the address keeps: the search ('q'), the Category and the order. */
export type Choice = 'q' | 'category' | 'sort'

export type HomeViewProps = {
  state: HomeState
  /** The Reader's search, '' for none. */
  search?: string
  /** The Category chosen, '' for all. One no longer on the list (an old link) shows everything. */
  category: string
  sort: Sort
  /** Search ('q'), choose a Category ('' for all) or an order ('az', or '' for newest). */
  onChoose: (name: Choice, value: string) => void
}

/** The Reader's home page: a hero with search, then a photo grid of Recipes with Category chips
 * and an order menu. */
export function HomeView({ state, search = '', category, sort, onChoose }: HomeViewProps) {
  return (
    <div className="flex min-h-screen flex-col bg-page text-ink">
      <SiteHeader current="home" />
      <main className="mx-auto w-full max-w-[1120px] flex-1 px-6">
        <section className="flex max-w-[680px] flex-col items-start gap-5 pt-12 pb-10 sm:pt-[72px] sm:pb-12">
          <h1 className="font-display text-hero leading-[1.08] font-bold tracking-[-0.02em]">
            Bake something good today.
          </h1>
          <p className="max-w-[560px] text-lead-lg text-muted">
            Clear, tested recipes with every step explained. Mostly baking, with a little everyday cooking.
          </p>
          {state.kind === 'found' && state.cards.length > 0 && (
            <SearchBox search={search} onSearch={(value) => onChoose('q', value)} />
          )}
        </section>
        {state.kind === 'loading' && <p className="pb-20 text-body text-muted">Loading…</p>}
        {state.kind === 'failed' && (
          <p role="alert" className="pb-20 text-body">
            {state.limited ?? 'Recipes couldn’t be loaded. Refresh the page to try again.'}
          </p>
        )}
        {state.kind === 'found' && (
          <Browse cards={state.cards} search={search} category={category} sort={sort} choose={onChoose} />
        )}
      </main>
      <SiteFooter
        link={
          <button type="button" onClick={() => window.scrollTo({ top: 0, behavior: 'smooth' })} className={`cursor-pointer ${footerLinkClass}`}>
            Back to top
          </button>
        }
      />
      {/* Timers started on a recipe page keep running and ringing here. */}
      <TimerBar />
    </div>
  )
}

function SearchBox({ search, onSearch }: { search: string; onSearch: (value: string) => void }) {
  // The grid narrows as the Reader types; the button (or Enter) just closes a phone's keyboard.
  return (
    <form
      role="search"
      onSubmit={(event) => {
        event.preventDefault()
        ;(document.activeElement as HTMLElement | null)?.blur()
      }}
      className="mt-2 flex w-full max-w-[520px] items-center gap-2.5 rounded-full border border-line-strong bg-card py-1.5 pr-1.5 pl-[18px] has-[input:focus-visible]:border-accent has-[input:focus-visible]:ring-2 has-[input:focus-visible]:ring-accent"
    >
      <svg aria-hidden="true" width="18" height="18" viewBox="0 0 24 24" fill="none" className="shrink-0 stroke-faint" strokeWidth="2" strokeLinecap="round">
        <circle cx="11" cy="11" r="7" />
        <path d="m20 20-3.5-3.5" />
      </svg>
      <label htmlFor="search" className="sr-only">
        Search Recipes
      </label>
      <input
        id="search"
        type="search"
        value={search}
        onChange={(event) => onSearch(event.target.value)}
        placeholder="Search brownies, bread, dinner…"
        className="min-w-0 flex-1 border-0 bg-transparent py-2 text-base text-ink outline-none placeholder:text-faint"
      />
      <button
        type="submit"
        className="min-h-11 cursor-pointer rounded-full bg-accent px-5 text-control font-semibold text-on-accent hover:bg-accent-hover"
      >
        Search
      </button>
    </form>
  )
}

function Browse({
  cards,
  search,
  category: asked,
  sort,
  choose,
}: {
  cards: RecipeCard[]
  search: string
  category: string
  sort: Sort
  choose: HomeViewProps['onChoose']
}) {
  const chips = categoryChips(cards)
  const category = chips.some((c) => c.name === asked) ? asked : ''

  if (cards.length === 0) {
    return (
      <div className="max-w-md pb-20">
        <h2 className="font-display text-title-sm font-bold">No Recipes yet</h2>
        <p className="mt-2 text-body text-muted">The first one is on its way. Check back soon.</p>
      </div>
    )
  }

  const shown = shownCards(cards, category, sort).filter((card) => matchesSearch(card, search))
  return (
    <section aria-labelledby="all-recipes" className="pt-2 pb-20">
      <div className="mb-5 flex flex-wrap items-center justify-between gap-4">
        <h2 id="all-recipes" className="font-display text-section-xl font-bold">
          All Recipes
        </h2>
        <div className="flex items-center gap-2.5 text-small text-muted">
          <label htmlFor="sort">Sort by</label>
          <select
            id="sort"
            value={sort}
            onChange={(event) => choose('sort', event.target.value === 'az' ? 'az' : '')}
            className="min-h-10 rounded-field border border-line-strong bg-card px-3 py-2 text-field text-ink"
          >
            <option value="newest">Newest</option>
            <option value="az">A to Z</option>
          </select>
        </div>
      </div>
      <div role="group" aria-label="Categories" className="mb-7 flex flex-wrap gap-2">
        <Chip label="All" on={category === ''} onClick={() => choose('category', '')} />
        {chips.map((c) => (
          <Chip key={c.name} label={c.name} on={category === c.name} onClick={() => choose('category', c.name)} />
        ))}
      </div>
      {shown.length === 0 ? (
        <p className="text-body text-muted">No Recipes match “{search.trim()}”.</p>
      ) : (
        <ul aria-label="Recipes" className="grid grid-cols-2 gap-x-4 gap-y-8 sm:grid-cols-[repeat(auto-fill,minmax(240px,1fr))] sm:gap-x-6">
          {shown.map((card) => (
            <li key={card.slug}>
              <Card card={card} />
            </li>
          ))}
        </ul>
      )}
    </section>
  )
}

function Chip({ label, on, onClick }: { label: string; on: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`min-h-10 shrink-0 cursor-pointer rounded-full border px-4 py-2 text-small font-medium whitespace-nowrap ${
        on ? 'border-ink bg-ink text-page' : 'border-line-strong bg-card text-ink hover:border-edge'
      }`}
    >
      {label}
    </button>
  )
}

function Card({ card }: { card: RecipeCard }) {
  return (
    <Link to={`/${card.slug}`} className="group flex flex-col gap-2.5 text-ink no-underline hover:text-ink">
      <CardPhoto card={card} />
      {card.category && <span className="text-caption text-faint">{card.category}</span>}
      <h3 className="font-display text-lead leading-[1.3] font-semibold decoration-accent decoration-2 underline-offset-4 group-hover:underline">
        {card.title}
      </h3>
      {card.byline && <span className="text-caption text-faint">By {card.byline}</span>}
      {card.time && (
        <span className="flex items-center gap-1.5 text-small text-muted">
          <ClockIcon className="size-3 sm:size-3.5" />
          <span className="sr-only">Time:</span>
          {card.time}
        </span>
      )}
    </Link>
  )
}

// Square like every photo (spec §9); object-cover fills it with an older, non-square one too.
function CardPhoto({ card }: { card: RecipeCard }) {
  const frame = 'aspect-square w-full rounded-card'
  if (card.photo) {
    return <img src={card.photo} alt="" loading="lazy" className={`${frame} bg-photo object-cover`} />
  }
  // A Recipe without a photo: its title on the photo colour, so the grid stays even.
  return (
    <div aria-hidden="true" className={`${frame} grid place-items-center overflow-hidden bg-photo p-4 text-faint`}>
      <span className="line-clamp-3 text-center font-display text-heading leading-tight font-semibold">{card.title}</span>
    </div>
  )
}
