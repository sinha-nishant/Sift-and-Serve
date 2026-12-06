import type { SupabaseClient } from '@supabase/supabase-js'
import { BASE_PATH } from '../basePath'

// Calls the Admin API with the session's access token, which FastAPI checks (aal2, the Author).
export async function adminFetch(
  supabase: SupabaseClient,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const { data } = await supabase.auth.getSession()
  const headers = new Headers(init.headers)
  if (data.session) headers.set('Authorization', `Bearer ${data.session.access_token}`)
  return fetch(`${BASE_PATH}/api/admin${path}`, { ...init, headers })
}
