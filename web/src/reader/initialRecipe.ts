import { createContext } from 'react'
import type { ReaderRecipe } from './recipe'

// A Recipe's page comes from the server already rendered (#82, spec §11): FastAPI puts the
// renderer's HTML in #root and the page it was rendered from (the Reader API's JSON at Hobbyist
// 1× with grams) in this <script>, so the web app hydrates that HTML without asking the API.
// api/src/recipes_api/share.py writes it.
export const INITIAL_RECIPE_ID = 'reader-recipe'

// The page the server rendered, if any: the recipe page starts from it instead of fetching.
export const InitialRecipe = createContext<ReaderRecipe | undefined>(undefined)

export function readInitialRecipe(doc: Document = document): ReaderRecipe | undefined {
  const text = doc.getElementById(INITIAL_RECIPE_ID)?.textContent
  if (!text) return undefined
  try {
    return JSON.parse(text) as ReaderRecipe
  } catch {
    return undefined
  }
}
