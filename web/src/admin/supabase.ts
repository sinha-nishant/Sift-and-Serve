import { createClient, type SupabaseClient } from '@supabase/supabase-js'
import { BASE_PATH } from '../basePath'

// The Admin area signs the Author in with Supabase Auth (spec §10). The project URL and
// publishable key come from FastAPI at run time, so one build works against recipes-dev and
// production. Only Admin pages import this module, so Reader pages never load supabase-js.

type AuthConfig = {
  supabaseUrl: string
  supabasePublishableKey: string
  // Set only where Supabase Auth's CAPTCHA (Cloudflare Turnstile) is on.
  turnstileSiteKey?: string
}

let config: Promise<AuthConfig> | undefined
let client: Promise<SupabaseClient> | undefined

function getAuthConfig(): Promise<AuthConfig> {
  config ??= loadAuthConfig().catch((error: unknown) => {
    config = undefined // let the next call try again
    throw error
  })
  return config
}

async function loadAuthConfig(): Promise<AuthConfig> {
  const response = await fetch(`${BASE_PATH}/api/auth-config`)
  if (!response.ok) throw new Error(`Sign-in isn't available (HTTP ${response.status}).`)
  return (await response.json()) as AuthConfig
}

export function getSupabase(): Promise<SupabaseClient> {
  client ??= loadClient().catch((error: unknown) => {
    client = undefined // let the next call try again
    throw error
  })
  return client
}

async function loadClient(): Promise<SupabaseClient> {
  const { supabaseUrl, supabasePublishableKey } = await getAuthConfig()
  // The session stays in localStorage and is refreshed in the background, so it lasts until
  // sign-out. A recovery link's tokens in the URL are picked up on load.
  return createClient(supabaseUrl, supabasePublishableKey, {
    auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
  })
}

// The Turnstile site key for the sign-in and forgot-password forms, or undefined when the
// server has none: then no widget is shown and no CAPTCHA token is sent.
export async function getTurnstileSiteKey(): Promise<string | undefined> {
  return (await getAuthConfig()).turnstileSiteKey || undefined
}
