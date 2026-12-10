import type { SupabaseClient } from '@supabase/supabase-js'
import { ok, type Schemas } from '../api'
import { adminFetch, kitchen } from './adminApi'
import type { CropFractions } from './crop'
import { detail } from './drafts'

// Photos (spec §9): the Admin API's photo routes. FastAPI checks the file, makes the two WebP
// files and stores them in Supabase Storage; the browser loads them from Supabase's CDN.

// The 1600 px square for the recipe page and the 600 px one for cards, as URLs.
export type Photo = Schemas['Photo']

export type StorageUsed = Schemas['StorageUsed']

export const MAX_PHOTO_BYTES = 20 * 1024 * 1024
export const TOO_LARGE = 'That photo is over 20 MB. Pick a smaller one.'
// What the file picker offers; FastAPI decides from the file's bytes.
export const ACCEPT = 'image/jpeg,image/png,image/webp,image/heic,image/heif,.heic,.heif'

const photoPath = (id: string) => `/recipes/${encodeURIComponent(id)}/photo`

export async function fetchPhoto(supabase: SupabaseClient, id: string): Promise<Photo | null> {
  const params = { path: { recipe_id: Number(id) } }
  return (await ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}/photo', { params }))).photo
}

// The file itself is the body (so a plain fetch, not the JSON client), and the square to keep
// (from the crop dialog) is in the query; without one FastAPI keeps the middle square. A file over 20 MB isn't sent at all (FastAPI
// would refuse it from its size before reading it).
export async function uploadPhoto(
  supabase: SupabaseClient,
  id: string,
  file: File,
  crop: CropFractions | null = null,
): Promise<Photo | null> {
  if (file.size > MAX_PHOTO_BYTES) throw new Error(TOO_LARGE)
  const query = crop
    ? `?${new URLSearchParams({ x: String(crop.x), y: String(crop.y), size: String(crop.size) })}`
    : ''
  const response = await adminFetch(supabase, `${photoPath(id)}${query}`, {
    method: 'PUT',
    headers: { 'Content-Type': file.type || 'application/octet-stream' },
    body: file,
  })
  if (!response.ok) throw new Error(await detail(response))
  return ((await response.json()) as Schemas['RecipePhoto']).photo
}

export function fetchStorageUsed(supabase: SupabaseClient): Promise<StorageUsed> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/storage'))
}

// "12.4 MB", "1 GB": decimal places only below 10.
export function formatBytes(bytes: number): string {
  const units = ['bytes', 'KB', 'MB', 'GB']
  let value = bytes
  let unit = 0
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024
    unit += 1
  }
  const shown = unit === 0 || value >= 10 ? Math.round(value) : Math.round(value * 10) / 10
  return `${shown} ${units[unit]}`
}
