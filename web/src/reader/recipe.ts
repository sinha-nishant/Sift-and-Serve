import { queryOptions } from '@tanstack/react-query'
import { api, type Schemas } from '../api'
import { queryKeys } from '../queryKeys'
import { responseError } from './limited'

// A published Recipe as FastAPI serves it (api/src/recipes_api/reader.py): every number is
// already formatted there, so the page only lays it out (spec §3).

// Step text: plain words, or a Reference's label with its kind ("temperature", "duration"…).
export type Part = Schemas['Part']
// `looked_up`: a value on this line was looked up, not written by the Author: it gets a Sources
// marker.
export type Line = Schemas['ReaderLine']
export type Need = Schemas['Need']
export type Step = Schemas['ReaderStep']
export type Level = ReaderRecipe['level']

// Each Level with its name and the line that says who it's for, as the Level picker shows them.
export const LEVELS: [Level, string, string][] = [
  ['beginner', 'Beginner', 'Talk me through it, with tips at every step'],
  ['hobbyist', 'Hobbyist', 'Light supervision'],
  ['expert', 'Expert', 'I don’t need instructions, I need a stopwatch'],
]
export type Factor = ReaderRecipe['factor']

// One of the ½×/1×/2× choices; an unavailable one says why (spec §5). Each says what it makes,
// in which pan and for how long ("32 brownies", "9×13 rectangular pan", "27–30 minutes").
export type ScaleChoice = Schemas['ScaleChoice']

// Every number formatted: the headnote is empty at Expert, where it's hidden; `time` is "About 1
// hr (25 min active)", or "" with no Total time; `category` "" while it has none; `byline` shown
// "By <byline>" (spec §17); `levels` the ones this Recipe has, in the control's order;
// `untested_warning` '' when this scale has none; `method_sources` the pages Beginner's tips
// drew on.
export type ReaderRecipe = Schemas['ReaderRecipe']

// Recipe chat's page (spec-reader-chat §3.5, §5.2): the Recipe at the chat's Version, as the
// Original or "With my changes", with the marks the API set (the page computes no diff). Each
// type is a ReaderRecipe's with the chat's fields, so the page's components draw either.
export type ChatRecipe = Schemas['ChatRecipe']
// `changed`: a run the word diff marked; `removed`: a Reference to a dropped line or Equipment item.
export type ChatPart = Schemas['ChatPart']
export type ChatLine = Schemas['ChatLine']
export type ChatMark = NonNullable<ChatLine['chat']>
export type LevelState = Schemas['ChatState']['level_states'][string]
// What the page's components draw: the live page, or a chat page with its marks.
export type MarkedPart = Part & { changed?: boolean; removed?: boolean }
export type MarkedLine = Line & { chat?: ChatMark | null; marks?: ChatLine['marks'] }
export type MarkedNeed = Need & { chat?: ChatMark | null }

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

// The same choices as the API's query; the defaults are left out.
function choicesParams({ level, factor, grams }: Choices) {
  return {
    ...(level === DEFAULT_CHOICES.level ? {} : { level }),
    ...(factor === DEFAULT_CHOICES.factor ? {} : { scale: String(factor) as '0.5' | '2' }),
    ...(grams ? {} : { grams }),
  }
}

export type RecipeResult = { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' }

export async function fetchRecipe(
  slug: string,
  choices: Choices = DEFAULT_CHOICES,
  signal?: AbortSignal,
): Promise<RecipeResult> {
  const { data, error, response } = await api.GET('/recipes/api/recipes/{slug}', {
    params: { path: { slug }, query: choicesParams(choices) },
    signal,
  })
  if (response.status === 404) return { kind: 'missing' }
  if (!data) throw responseError(response.status, error)
  return { kind: 'found', recipe: data }
}

/** The Recipe's page for these choices, as a query. A choice other than the defaults that the
 * Recipe doesn't offer (its 404) fails, "Choice not offered", so the page shown stays; only the
 * default page's 404 means the Recipe isn't there. */
export function recipeQuery(slug: string, choices: Choices) {
  const query = choicesQuery(choices)
  return queryOptions({
    queryKey: queryKeys.recipe(slug, query),
    queryFn: async ({ signal }): Promise<RecipeResult> => {
      const result = await fetchRecipe(slug, choices, signal)
      if (query !== '' && result.kind === 'missing') throw new Error('Choice not offered')
      return result
    },
    // Kept for as long as the tab is open, unwatched too (a prefetched Level, a scale the Reader
    // moved off): switching back within the visit asks nothing, and a later visit shows it at once
    // (visit.ts). TanStack's default would drop each one five minutes after it was last on screen.
    gcTime: Infinity,
  })
}
