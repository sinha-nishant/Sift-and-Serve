import type { SupabaseClient } from '@supabase/supabase-js'
import { ok, type Schemas } from '../api'
import { kitchen } from './adminApi'
import type { Draft } from './drafts'

// Milestones (spec §7): a saved copy of a Recipe at each Publish that changed it. What
// `GET /admin/recipes/<id>/milestones[/<number>]` return (api/src/recipes_api/milestones.py).

export const REPLACES_PENDING = 'This replaces your pending changes.'

// `by_the_admin`: the Admin published it (spec §17).
export type MilestoneSummary = Schemas['MilestoneSummary']
export type MilestoneList = Schemas['MilestoneList']

// One Milestone in full. `content` is laid out like the Working copy (without its Issues), with
// the Category under its name now; the scales are as stored at that Publish.
export type Milestone = Schemas['Milestone']

const milestone = (id: string, number: string) => ({
  params: { path: { recipe_id: Number(id), number: Number(number) } },
})

export function fetchMilestones(supabase: SupabaseClient, id: string): Promise<MilestoneList> {
  const params = { path: { recipe_id: Number(id) } }
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}/milestones', { params }))
}

export function fetchMilestone(supabase: SupabaseClient, id: string, number: string): Promise<Milestone> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/recipes/{recipe_id}/milestones/{number}', milestone(id, number)))
}

// The Milestone becomes the Recipe's pending changes; nothing goes live. Pending changes already
// there are replaced only with `replacePending` (the Author was warned); otherwise FastAPI
// refuses with "This replaces your pending changes." (made on another device meanwhile, say).
export function restoreMilestone(
  supabase: SupabaseClient,
  id: string,
  number: string,
  replacePending: boolean,
): Promise<Draft> {
  return ok(
    kitchen(supabase).POST('/recipes/api/admin/recipes/{recipe_id}/milestones/{number}/restore', {
      ...milestone(id, number),
      body: { replace_pending: replacePending },
    }),
  )
}

// "7 Dec 2026, 06:00", in the Author's own time zone.
export function milestoneDate(iso: string): string {
  return new Date(iso).toLocaleString('en-GB', {
    day: 'numeric',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}
