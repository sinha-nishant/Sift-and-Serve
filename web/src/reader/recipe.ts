import { BASE_PATH } from '../basePath'
import { responseError } from './limited'

// A published Recipe as FastAPI serves it (api/src/recipes_api/reader.py): every number is
// already formatted there, so the page only lays it out (spec §3).

// Step text: plain words, or a Reference's label with its kind ("temperature", "duration"…).
export type Part = { text: string; kind?: string }

export type Line = {
  amount: string
  item: string
  brand: string
  prep_note: string
  substitution_note: string
  optional: boolean
  // A value on this line was looked up, not written by the Author: it gets a Sources marker.
  looked_up: boolean
}

export type Need = { amount: string; item: string }

export type Step = {
  number: number
  of: number
  parts: Part[]
  substeps: { number: string; parts: Part[] }[]
  needs: Need[]
}

export type Level = 'beginner' | 'hobbyist' | 'expert'

// Each Level with its name and the line that says who it's for, as the Level picker shows them.
export const LEVELS: [Level, string, string][] = [
  ['beginner', 'Beginner', 'Talk me through it, with tips at every step'],
  ['hobbyist', 'Hobbyist', 'Light supervision'],
  ['expert', 'Expert', 'I don’t need instructions, I need a stopwatch'],
]
export type Factor = 0.5 | 1 | 2

// One of the ½×/1×/2× choices; an unavailable one says why (spec §5). Each says what it makes,
// in which pan and for how long ("32 brownies", "9×13 rectangular pan", "27–30 minutes").
export type ScaleChoice = {
  factor: Factor
  label: string
  available: boolean
  reason: string
  makes: string
  pan: string | null
  bake_time: string
}

export type ReaderRecipe = {
  slug: string
  level: Level
  factor: Factor
  grams: boolean
  title: string
  // Empty at Expert, where the Headnote is hidden.
  headnote: string
  // The 1600 px file for this page and the 600 px one for cards, as URLs; null without a photo.
  photo: { large: string; small: string } | null
  makes: string
  // "About 1 hr (25 min active)", or "" with no Total time.
  time: string
  // The Category, linked to it on the home page; "" while it has none.
  category: string
  // The Recipe's Author's Byline, shown "By <byline>" (spec §17).
  byline: string
  pan: string | null
  equipment: string[]
  groups: { name: string; lines: Line[] }[]
  sources: { item: string; sources: { name: string; url: string | null }[] }[]
  scales: ScaleChoice[]
  // The levels this Recipe has, in the control's order (a published one has all three).
  levels: Level[]
  // The untested-scale warning's text, or '' when this scale has none.
  untested_warning: string
  // At Beginner, the pages its tips drew on.
  method_sources: { url: string; title: string }[]
  opening_note: string
  method: Step[]
}

// What the Reader picked. Never remembered: every visit, and every shared link, opens these.
export type Choices = { level: Level; factor: Factor; grams: boolean }
export const DEFAULT_CHOICES: Choices = { level: 'hobbyist', factor: 1, grams: true }

export function choicesQuery({ level, factor, grams }: Choices): string {
  const query = new URLSearchParams()
  if (level !== DEFAULT_CHOICES.level) query.set('level', level)
  if (factor !== DEFAULT_CHOICES.factor) query.set('scale', String(factor))
  if (!grams) query.set('grams', 'false')
  const text = query.toString()
  return text ? `?${text}` : ''
}

export type RecipeResult = { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' }

export async function fetchRecipe(
  slug: string,
  choices: Choices = DEFAULT_CHOICES,
  signal?: AbortSignal,
): Promise<RecipeResult> {
  const url = `${BASE_PATH}/api/recipes/${encodeURIComponent(slug)}${choicesQuery(choices)}`
  const response = await fetch(url, { signal })
  if (response.status === 404) return { kind: 'missing' }
  if (!response.ok) throw await responseError(response)
  return { kind: 'found', recipe: (await response.json()) as ReaderRecipe }
}
