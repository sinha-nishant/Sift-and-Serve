import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router'
import { limitedMessage } from './limited'
import { categoryChips, fetchRecipeCards, shownCards, type RecipeCard, type Sort } from './home'

// The Reader's home page, /recipes (spec §8 Home page, layout A; prototype
// planning/prototypes/browsing): a photo grid of published Recipes, newest first or A–Z, with
// Category chips. No search or tags. The Category and order live in the address, so Back from
// a recipe returns to the same view.

type State = { kind: 'loading' } | { kind: 'found'; cards: RecipeCard[] } | { kind: 'failed'; limited?: string }

export function HomePage() {
  const [state, setState] = useState<State>({ kind: 'loading' })

  useEffect(() => {
    const controller = new AbortController()
    fetchRecipeCards(controller.signal)
      .then((cards) => setState({ kind: 'found', cards }))
      .catch((error: unknown) => {
        if (!controller.signal.aborted) setState({ kind: 'failed', limited: limitedMessage(error) })
      })
    return () => controller.abort()
  }, [])

  return (
    <div className="min-h-screen bg-flour text-cocoa antialiased">
      <header className="mx-auto max-w-6xl px-5 pt-8 sm:pt-12">
        <h1 className="font-display text-4xl leading-none sm:text-5xl">Recipes</h1>
        <p className="mt-2 text-crumb">What I bake at home, written so you can bake it too.</p>
      </header>
      <main className="mx-auto max-w-6xl px-5 pb-24">
        {state.kind === 'loading' && <p className="mt-8 text-crumb">Loading…</p>}
        {state.kind === 'failed' && (
          <p role="alert" className="mt-8">
            {state.limited ?? 'Recipes couldn’t be loaded. Refresh the page to try again.'}
          </p>
        )}
        {state.kind === 'found' && <Browse cards={state.cards} />}
      </main>
    </div>
  )
}

function Browse({ cards }: { cards: RecipeCard[] }) {
  const [params, setParams] = useSearchParams()
  const chips = categoryChips(cards)
  // A Category no longer on the list (an old link) shows everything.
  const category = chips.some((c) => c.name === params.get('category')) ? params.get('category')! : ''
  const sort: Sort = params.get('sort') === 'az' ? 'az' : 'newest'

  const choose = (name: 'category' | 'sort', value: string) =>
    setParams(
      (prev) => {
        const next = new URLSearchParams(prev)
        if (value) next.set(name, value)
        else next.delete(name)
        return next
      },
      { replace: true },
    )

  if (cards.length === 0) {
    return (
      <div className="mt-10 max-w-md">
        <h2 className="font-display text-2xl">No recipes yet</h2>
        <p className="mt-2 text-crumb">The first one is on its way. Check back soon.</p>
      </div>
    )
  }

  return (
    <>
      <div className="mt-8 flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div
          role="group"
          aria-label="Categories"
          className="-mx-5 flex gap-2 overflow-x-auto px-5 [scrollbar-width:none] sm:mx-0 sm:flex-wrap sm:px-0"
        >
          <Chip label="All" count={cards.length} on={category === ''} onClick={() => choose('category', '')} />
          {chips.map((c) => (
            <Chip
              key={c.name}
              label={c.name}
              count={c.count}
              on={category === c.name}
              onClick={() => choose('category', c.name)}
            />
          ))}
        </div>
        <div role="group" aria-label="Order" className="inline-flex shrink-0 self-start rounded-full bg-white p-0.5 text-sm ring-1 ring-line sm:self-auto">
          {(
            [
              ['newest', 'Newest'],
              ['az', 'A–Z'],
            ] as const
          ).map(([value, label]) => (
            <button
              key={value}
              type="button"
              aria-pressed={sort === value}
              onClick={() => choose('sort', value === 'az' ? 'az' : '')}
              className={`rounded-full px-3 py-1 font-semibold ${sort === value ? 'bg-cocoa text-flour' : 'text-crumb hover:text-cocoa'}`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <ul
        aria-label="Recipes"
        className="mt-6 grid grid-cols-2 gap-x-4 gap-y-8 sm:gap-x-6 sm:gap-y-10 md:grid-cols-3 lg:grid-cols-4"
      >
        {shownCards(cards, category, sort).map((card) => (
          <li key={card.slug}>
            <Card card={card} />
          </li>
        ))}
      </ul>
    </>
  )
}

function Chip({ label, count, on, onClick }: { label: string; count: number; on: boolean; onClick: () => void }) {
  return (
    <button
      type="button"
      aria-pressed={on}
      onClick={onClick}
      className={`shrink-0 rounded-full px-3.5 py-1.5 text-sm font-semibold whitespace-nowrap ring-1 ${
        on ? 'bg-cocoa text-flour ring-cocoa' : 'bg-white text-cocoa ring-line hover:ring-crumb'
      }`}
    >
      {label} <span className={`font-normal ${on ? 'text-flour/70' : 'text-crumb'}`}>{count}</span>
    </button>
  )
}

function Card({ card }: { card: RecipeCard }) {
  return (
    <Link to={`/${card.slug}`} className="group block">
      <CardPhoto card={card} />
      <h2 className="mt-2.5 font-display text-lg leading-snug decoration-pistachio underline-offset-4 group-hover:underline sm:text-xl">
        {card.title}
      </h2>
      {card.makes && <p className="mt-1 text-sm text-crumb">Makes {card.makes}</p>}
      {card.time && <p className="text-sm text-crumb">{card.time}</p>}
    </Link>
  )
}

// Soft blocks from the page's palette for a Recipe without a photo, picked by its slug so a
// card keeps its colour.
const BLOCKS = [
  'bg-pistachio-soft text-pistachio',
  'bg-butter text-cocoa',
  'bg-[#f7e1e5] text-[#a8324a]',
  'bg-[#efe4da] text-cocoa',
]

function blockFor(slug: string) {
  let hash = 0
  for (const ch of slug) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0
  return BLOCKS[hash % BLOCKS.length]
}

function CardPhoto({ card }: { card: RecipeCard }) {
  const frame = 'aspect-[4/3] w-full rounded-2xl ring-1 ring-black/5'
  if (card.photo) {
    return <img src={card.photo} alt="" loading="lazy" className={`${frame} bg-line object-cover`} />
  }
  return (
    <div aria-hidden="true" className={`${frame} ${blockFor(card.slug)} grid place-items-center overflow-hidden p-4`}>
      <span className="line-clamp-3 text-center font-display text-xl leading-tight sm:text-2xl">{card.title}</span>
    </div>
  )
}
