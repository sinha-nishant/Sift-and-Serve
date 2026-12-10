import type { SupabaseClient } from '@supabase/supabase-js'
import { ok, type Schemas } from '../api'
import { kitchen } from './adminApi'

// What `GET /admin/categories` lists (api/src/recipes_api/categories.py): every Category, A to Z,
// with how many Recipes are in it and how many of those are published. There is no delete.
// categories.py's MAX_NAME_CHARACTERS; a longer name already on the list may be kept.
export const MAX_NAME_CHARACTERS = 60

export type Category = Schemas['Category']

export async function fetchCategories(supabase: SupabaseClient): Promise<Category[]> {
  return (await ok(kitchen(supabase).GET('/recipes/api/admin/categories'))).categories
}

// Renames one Category; the server answers with it as the list shows it.
export async function renameCategory(supabase: SupabaseClient, id: number, name: string): Promise<Category> {
  const params = { path: { category_id: id } }
  return (await ok(kitchen(supabase).PUT('/recipes/api/admin/categories/{category_id}', { params, body: { name } })))
    .category
}
