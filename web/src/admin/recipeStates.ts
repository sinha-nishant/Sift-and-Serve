import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'
import { detail } from './drafts'

// What `GET /admin/recipes` lists (api/src/recipes_api/recipe_list.py): every Recipe with its
// state, whether it has pending changes, and where its Publishing flow stands. Archived Recipes
// are listed only behind the "Archived" filter. There is no delete.

export type RecipeState = 'draft' | 'published' | 'unpublished' | 'archived'

export type Progress = 'processing' | 'ready_to_review' | 'ready_to_publish' | 'needs_attention'

export type ListedRecipe = {
  id: number
  title: string
  slug: string
  state: RecipeState
  first_published_at: string | null
  created_at: string
  // Edits to a published or unpublished Recipe that aren't live yet.
  pending_changes: boolean
  // Null when nothing is in progress.
  progress: Progress | null
  // Its Author's Byline: the Admin's list shows everyone's (spec §17).
  byline?: string
  // The Admin unpublished it and hasn't released it: its Author can't make it live.
  locked?: boolean
  // The Admin changed its pending changes.
  admin_changed?: boolean
}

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

export type RecipeList = { recipes: ListedRecipe[]; archived: number }

export async function fetchRecipes(
  supabase: SupabaseClient,
  archived: boolean,
  category?: number,
): Promise<RecipeList> {
  const query = new URLSearchParams()
  if (archived) query.set('archived', 'true')
  if (category !== undefined) query.set('category', String(category))
  const search = query.toString()
  const response = await adminFetch(supabase, search ? `/recipes?${search}` : '/recipes')
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as RecipeList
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
  const response = await adminFetch(supabase, `/recipes/${id}/${move}`, {
    method: 'POST',
    ...(choice ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ with: choice }) } : {}),
  })
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as {
      detail?: unknown
      reasons?: unknown
      pending_changes?: unknown
    }
    const message = typeof body.detail === 'string' ? body.detail : `HTTP ${response.status}`
    if (body.pending_changes === true) throw new ChoiceNeeded(message)
    const reasons = Array.isArray(body.reasons) ? body.reasons.filter((r) => typeof r === 'string') : []
    throw new Error(reasons.length ? `${message} ${reasons.join('; ')}.` : message)
  }
  return ((await response.json()) as { recipe: ListedRecipe }).recipe
}
