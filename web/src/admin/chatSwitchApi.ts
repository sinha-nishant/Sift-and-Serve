import type { SupabaseClient } from '@supabase/supabase-js'
import { ok, type Schemas } from '../api'
import { kitchen } from './adminApi'

// The Admin's Recipe chat switch (spec-reader-chat §10.6): `/recipes/api/admin/chat`.

export type ChatSwitchState = Schemas['ChatSwitch']

export function fetchChatSwitch(supabase: SupabaseClient): Promise<ChatSwitchState> {
  return ok(kitchen(supabase).GET('/recipes/api/admin/chat'))
}

export function setChatSwitch(supabase: SupabaseClient, enabled: boolean): Promise<ChatSwitchState> {
  return ok(kitchen(supabase).PUT('/recipes/api/admin/chat', { body: { enabled } }))
}
