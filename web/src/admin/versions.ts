import type { SupabaseClient } from '@supabase/supabase-js'
import { queryOptions, skipToken } from '@tanstack/react-query'
import { ok, type Schemas } from '../api'
import { queryKeys } from '../queryKeys'
import { kitchen } from './adminApi'
import type { Draft } from './drafts'

// Versions (spec §7): a saved copy of a Recipe at each Publish that changed it. What
// `GET /admin/recipes/<id>/versions[/<number>]` return (api/src/recipes_api/versions.py).

export const REPLACES_PENDING = 'This replaces your pending changes.'

// `by_the_admin`: the Admin published it (spec §17).
export type VersionSummary = Schemas['VersionSummary']
export type VersionList = Schemas['VersionList']

// One Version in full. `content` is laid out like the Working copy (without its Issues), with
// the Category under its name now; the scales are as stored at that Publish.
export type Version = Schemas['Version']

const version = (id: string, number: string) => ({
  params: { path: { recipe_id: Number(id), number: Number(number) } },
})

export function fetchVersions(supabase: SupabaseClient, id: string): Promise<VersionList> {
  const params = { path: { recipe_id: Number(id) } }
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}/versions', { params }))
}

export function fetchVersion(supabase: SupabaseClient, id: string, number: string): Promise<Version> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}/versions/{number}', version(id, number)))
}

// The `['versions', id]` query: the Versions page's list, and a Version's page reads the
// Recipe's state and pending changes from it. Without a signed-in client it waits.
export const versionsQuery = (supabase: SupabaseClient | undefined, id: string) =>
  queryOptions({ queryKey: queryKeys.versions(id), queryFn: supabase ? () => fetchVersions(supabase, id) : skipToken })

export const versionQuery = (supabase: SupabaseClient | undefined, id: string, number: string) =>
  queryOptions({
    queryKey: queryKeys.version(id, number),
    queryFn: supabase ? () => fetchVersion(supabase, id, number) : skipToken,
  })

// The Version becomes the Recipe's pending changes; nothing goes live. Pending changes already
// there are replaced only with `replacePending` (the Author was warned); otherwise FastAPI
// refuses with "This replaces your pending changes." (made on another device meanwhile, say).
export function restoreVersion(
  supabase: SupabaseClient,
  id: string,
  number: string,
  replacePending: boolean,
): Promise<Draft> {
  return ok(
    kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/versions/{number}/restore', {
      ...version(id, number),
      body: { replace_pending: replacePending },
    }),
  )
}

// "7 Dec 2026, 06:00", in the Author's own time zone.
export function versionDate(iso: string): string {
  return new Date(iso).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
