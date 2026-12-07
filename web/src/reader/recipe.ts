import { BASE_PATH } from '../basePath'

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

export type ReaderRecipe = {
  slug: string
  title: string
  headnote: string
  photo: string | null
  makes: string
  pan: string | null
  equipment: string[]
  groups: { name: string; lines: Line[] }[]
  sources: { item: string; sources: { name: string; url: string | null }[] }[]
  opening_note: string
  method: Step[]
}

export type RecipeResult = { kind: 'found'; recipe: ReaderRecipe } | { kind: 'missing' }

export async function fetchRecipe(slug: string, signal?: AbortSignal): Promise<RecipeResult> {
  const response = await fetch(`${BASE_PATH}/api/recipes/${encodeURIComponent(slug)}`, { signal })
  if (response.status === 404) return { kind: 'missing' }
  if (!response.ok) throw new Error(`HTTP ${response.status}`)
  return { kind: 'found', recipe: (await response.json()) as ReaderRecipe }
}
