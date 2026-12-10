import type { SupabaseClient } from '@supabase/supabase-js'
import { errorField, errorText, ok, type Schemas } from '../api'
import { kitchen } from './adminApi'

// What `GET /admin/recipes` lists (api/src/recipes_api/recipe_list.py): every Recipe with its
// state, whether it has pending changes, and where its Publishing flow stands. Archived Recipes
// are listed only behind the "Archived" filter. There is no delete.

export type RecipeState = Schemas['RecipeState']

export type ListedRecipe = Schemas['ListedRecipe']
export type Progress = NonNullable<ListedRecipe['progress']>

export const STATE_TEXT: Record<RecipeState, string> = {
  draft: 'Draft',
  published: 'Published',
  unpublished: 'Unpublished',
  archived: 'Archived',
}

export const PROGRESS_TEXT: Record<Progress, string> = {
  processing: 'Processing…',
  ready_to_review: 'Ready to review',
  ready_to_publish: 'Ready to publish',
  needs_attention: 'Needs attention',
}

export type RecipeList = Schemas['RecipeList']

export function fetchRecipes(supabase: SupabaseClient, archived: boolean, category?: number): Promise<RecipeList> {
  const query = { ...(archived ? { archived } : {}), ...(category === undefined ? {} : { category }) }
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes', { params: { query } }))
}

// The state moves: published → unpublished → published (republish), draft or unpublished →
// archived, archived → draft (unarchive); and the Admin's release of a Recipe they locked.
export type Move = 'unpublish' | 'republish' | 'archive' | 'unarchive' | 'release'

// Republishing a Recipe with pending changes: what was last live, or the changes.
export type RepublishChoice = 'live' | 'changes'

// A Republish refused because the Recipe has pending changes: the Author chooses first.
export class ChoiceNeeded extends Error {
  constructor(message: string) {
    super(message)
    this.name = 'ChoiceNeeded'
  }
}

// Answers with the Recipe as the list shows it now. Republishing the changes may answer before
// they are live (stale Revisions are rewritten first): the Recipe then shows "Processing…".
export async function moveRecipe(
  supabase: SupabaseClient,
  id: number,
  move: Move,
  choice?: RepublishChoice,
): Promise<ListedRecipe> {
  const params = { path: { recipe_id: id } }
  const { data, error, response } = await kitchen(supabase).POST(`/recipes/api/admin/recipes/{recipe_id}/${move}`, {
    params,
    ...(choice ? { body: { with: choice } } : {}),
  })
  if (!data) {
    const message = errorText(error, response.status)
    if (errorField(error, 'pending_changes') === true) throw new ChoiceNeeded(message)
    const reasons = errorField(error, 'reasons')
    const listed = Array.isArray(reasons) ? reasons.filter((r) => typeof r === 'string') : []
    throw new Error(listed.length ? `${message} ${listed.join('; ')}.` : message)
  }
  return data.recipe
}
