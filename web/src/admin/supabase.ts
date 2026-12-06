import { createClient, type SupabaseClient } from '@supabase/supabase-js'
import { BASE_PATH } from '../basePath'

// The Admin area signs the Author in with Supabase Auth (spec §10). The project URL and
// publishable key come from FastAPI at run time, so one build works against recipes-dev and
// production. Only Admin pages import this module, so Reader pages never load supabase-js.

let client: Promise<SupabaseClient> | undefined

export function getSupabase(): Promise<SupabaseClient> {
  client ??= loadClient().catch((error: unknown) => {
    client = undefined // let the next call try again
    throw error
  })
  return client
}

async function loadClient(): Promise<SupabaseClient> {
  const response = await fetch(`${BASE_PATH}/api/auth-config`)
  if (!response.ok) throw new Error(`Sign-in isn't available (HTTP ${response.status}).`)
  const config = (await response.json()) as {
    supabaseUrl: string
    supabasePublishableKey: string
  }
  // The session stays in localStorage and is refreshed in the background, so it lasts until
  // sign-out. A recovery link's tokens in the URL are picked up on load.
  return createClient(config.supabaseUrl, config.supabasePublishableKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
  })
}
