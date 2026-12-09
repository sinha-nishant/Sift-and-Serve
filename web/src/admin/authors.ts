import type { SupabaseClient } from '@supabase/supabase-js'
import { adminFetch } from './adminApi'
import { detail } from './drafts'

// The Admin's Authors page (spec §17): Authors, open Invitations and waiting Waitlist requests.
export type ListedAuthor = {
  user_id: string
  byline: string
  is_admin: boolean
  removed_at: string | null
  recipes: number
}
export type Invitation = { id: number; email: string; byline: string; invited_at: string }
export type WaitlistRequest = { id: number; email: string; name: string; requested_at: string }
export type AuthorsList = { authors: ListedAuthor[]; invitations: Invitation[]; waitlist: WaitlistRequest[] }

export async function fetchAuthors(supabase: SupabaseClient): Promise<AuthorsList> {
  const response = await adminFetch(supabase, '/authors')
  if (!response.ok) throw new Error(await detail(response))
  return (await response.json()) as AuthorsList
}

async function post(supabase: SupabaseClient, path: string, body?: unknown): Promise<void> {
  const response = await adminFetch(supabase, path, {
    method: 'POST',
    ...(body === undefined ? {} : { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }),
  })
  if (!response.ok) throw new Error(await detail(response))
}

export const invite = (supabase: SupabaseClient, email: string, byline: string) =>
  post(supabase, '/invitations', { email, byline })
export const revokeInvitation = (supabase: SupabaseClient, id: number) => post(supabase, `/invitations/${id}/revoke`)
export const removeAuthor = (supabase: SupabaseClient, userId: string) => post(supabase, `/authors/${userId}/remove`)
export const approveRequest = (supabase: SupabaseClient, id: number) => post(supabase, `/waitlist/${id}/approve`)
export const declineRequest = (supabase: SupabaseClient, id: number) => post(supabase, `/waitlist/${id}/decline`)
