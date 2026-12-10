import { BASE_PATH } from '../basePath'
import { responseError } from './limited'

// The home page's cards as FastAPI serves them (api/src/recipes_api/home.py), newest first:
// the Yield and times are already worded there (spec §3).
export type RecipeCard = {
  slug: string
  title: string
  // The 600 px photo's URL (from Supabase's CDN); null for a Recipe without a photo.
  photo: string | null
  makes: string
  time: string
  category: string | null
  // "By <byline>" (spec §17).
  byline: string
}

export async function fetchRecipeCards(signal?: AbortSignal): Promise<RecipeCard[]> {
  const response = await fetch(`${BASE_PATH}/api/recipes`, { signal })
  if (!response.ok) throw await responseError(response)
  return ((await response.json()) as { recipes: RecipeCard[] }).recipes
}

/** The Showcase Recipe's card (CONTEXT.md): the Admin's oldest Recipe still published, which the
 * Demo links and the Tour walks through. None when the Admin has none published. */
export async function fetchShowcase(signal?: AbortSignal): Promise<RecipeCard | undefined> {
  const response = await fetch(`${BASE_PATH}/api/recipes`, { signal })
  if (!response.ok) throw await responseError(response)
  const body = (await response.json()) as { recipes: RecipeCard[]; showcase: string | null }
  return body.recipes.find((card) => card.slug === body.showcase)
}

// "Pão de Queijo" sorts with the Ps; case and accents never change the order.
const sortKey = (title: string) =>
  title
    .normalize('NFD')
    .replace(/[̀-ͯ]/g, '')
    .toLowerCase()

export type Sort = 'newest' | 'az'

// The cards in one Category ('' for all of them), in the chosen order.
export function shownCards(cards: RecipeCard[], category: string, sort: Sort): RecipeCard[] {
  const inCategory = category ? cards.filter((card) => card.category === category) : cards
  if (sort === 'newest') return inCategory
  return [...inCategory].sort((a, b) => sortKey(a.title).localeCompare(sortKey(b.title)))
}

// Only Categories with a published Recipe get a chip, A–Z, with how many each has.
export function categoryChips(cards: RecipeCard[]): { name: string; count: number }[] {
  const counts = new Map<string, number>()
  for (const card of cards) {
    if (card.category) counts.set(card.category, (counts.get(card.category) ?? 0) + 1)
  }
  return [...counts]
    .map(([name, count]) => ({ name, count }))
    .sort((a, b) => sortKey(a.name).localeCompare(sortKey(b.name)))
}

// Whether a card answers the Reader's search: every word of it in the title or the Category,
// ignoring case and accents ("queijo" finds "Pão de Queijo", "bread" every Bread).
export function matchesSearch(card: RecipeCard, search: string): boolean {
  const words = sortKey(search).split(/\s+/).filter(Boolean)
  const text = sortKey(`${card.title} ${card.category ?? ''}`)
  return words.every((word) => text.includes(word))
}
