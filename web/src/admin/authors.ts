import type { SupabaseClient } from '@supabase/supabase-js'
import { ok, type Schemas } from '../api'
import { kitchen } from './adminApi'

// The Admin's Authors page (spec §17): Authors, open Invitations and waiting Waitlist requests.
export type ListedAuthor = Schemas['ListedAuthor']
export type Invitation = Schemas['Invitation']
export type WaitlistRequest = Schemas['WaitlistRequest']
export type AuthorsList = Schemas['AuthorsPage']

export function fetchAuthors(supabase: SupabaseClient): Promise<AuthorsList> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/authors'))
}

export async function invite(supabase: SupabaseClient, email: string, byline: string): Promise<void> {
  await ok(kitchen(supabase).POST('/recipes/api/admin/invitations', { body: { email, byline } }))
}

export async function revokeInvitation(supabase: SupabaseClient, id: number): Promise<void> {
  const params = { path: { invitation_id: id } }
  await ok(kitchen(supabase).POST('/recipes/api/admin/invitations/{invitation_id}/revoke', { params }))
}

export async function removeAuthor(supabase: SupabaseClient, userId: string): Promise<void> {
  const params = { path: { user_id: userId } }
  await ok(kitchen(supabase).POST('/recipes/api/admin/authors/{user_id}/remove', { params }))
}

export async function approveRequest(supabase: SupabaseClient, id: number): Promise<void> {
  const params = { path: { request_id: id } }
  await ok(kitchen(supabase).POST('/recipes/api/admin/waitlist/{request_id}/approve', { params }))
}

export async function declineRequest(supabase: SupabaseClient, id: number): Promise<void> {
  const params = { path: { request_id: id } }
  await ok(kitchen(supabase).POST('/recipes/api/admin/waitlist/{request_id}/decline', { params }))
}
