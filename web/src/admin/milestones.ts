import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'
import { detail, type Draft, type Revision, type RevisionLevel, type Scale, type WorkingCopy } from './drafts'
import type { Photo } from './photos'

// Milestones (spec §7): a saved copy of a Recipe at each Publish that changed it. What
// `GET /admin/recipes/<id>/milestones[/<number>]` return (api/src/recipes_api/milestones.py).

export const REPLACES_PENDING = 'This replaces your pending changes.'

// `by_the_admin`: the Admin published it (spec §17).
export type MilestoneSummary = { number: number; published_at: string; title: string; by_the_admin?: boolean }

export type MilestoneList = {
  recipe: { id: number; title: string; slug: string; state: string; pending_changes: boolean }
  milestones: MilestoneSummary[]
}

// One Milestone in full. `content` is laid out like the Working copy (without its Issues), with
// the Category under its name now; the scales are as stored at that Publish.
export type Milestone = {
  milestone: { number: number; published_at: string }
  content: Omit<WorkingCopy, 'issues'>
  revisions: Partial<Record<RevisionLevel, Revision>>
  scales: Scale[]
  photo: Photo | null
}

const base = (id: string) => `/recipes/${encodeURIComponent(id)}/milestones`

export async function fetchMilestones(supabase: SupabaseClient, id: string): Promise<MilestoneList> {
  const response = await adminFetch(supabase, base(id))
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as MilestoneList
}

export async function fetchMilestone(supabase: SupabaseClient, id: string, number: string): Promise<Milestone> {
  const response = await adminFetch(supabase, `${base(id)}/${encodeURIComponent(number)}`)
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Milestone
}

// The Milestone becomes the Recipe's pending changes; nothing goes live. Pending changes already
// there are replaced only with `replacePending` (the Author was warned); otherwise FastAPI
// refuses with "This replaces your pending changes." (made on another device meanwhile, say).
export async function restoreMilestone(
  supabase: SupabaseClient,
  id: string,
  number: string,
  replacePending: boolean,
): Promise<Draft> {
  const response = await adminFetch(supabase, `${base(id)}/${encodeURIComponent(number)}/restore`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ replace_pending: replacePending }),
  })
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as Draft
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
