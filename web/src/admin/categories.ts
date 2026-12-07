import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'
import { detail } from './drafts'

// What `GET /admin/categories` lists (api/src/recipes_api/categories.py): every Category, A to Z,
// with how many Recipes are in it and how many of those are published. There is no delete.
// categories.py's MAX_NAME_CHARACTERS; a longer name already on the list may be kept.
export const MAX_NAME_CHARACTERS = 60

export type Category ={ id: number; name: string; recipes: number; published: number }

export async function fetchCategories(supabase: SupabaseClient): Promise<Category[]> {
  const response = await adminFetch(supabase, '/categories')
  if (!response.ok) throw new Error(await detail(response))
  return ((await response.json()) as { categories: Category[] }).categories
}

// Renames one Category; the server answers with it as the list shows it.
export async function renameCategory(
  supabase: SupabaseClient,
  id: number,
  name: string,
): Promise<Category> {
  const response = await adminFetch(supabase, `/categories/${id}`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  })
  if (!response.ok) throw new Error(await detail(response))
  return ((await response.json()) as { category: Category }).category
}
