import type { SupabaseClient } from '@supabase/supabase-js'
import { apiClient, type Api } from '../api'
import { BASE_PATH } from '../basePath'

async function authorization(supabase: SupabaseClient): Promise<string | undefined> {
  const { data } = await supabase.auth.getSession()
  return data.session ? `Bearer ${data.session.access_token}` : undefined
}

const clients = new WeakMap<SupabaseClient, Api>()

/** The Kitchen API, `/recipes/api/admin/...`, with the session's access token, which FastAPI
 * checks (aal2, the Author). One client for each Supabase client. */
export function kitchen(supabase: SupabaseClient): Api {
  let client = clients.get(supabase)
  if (!client) {
    client = apiClient()
    client.use({
      async onRequest({ request }) {
        const token = await authorization(supabase)
        if (token) request.headers.set('Authorization', token)
      },
    })
    clients.set(supabase, client)
  }
  return client
}

// The same token on a plain fetch, for what isn't JSON (a photo upload).
export async function adminFetch(
  supabase: SupabaseClient,
  path: string,
  init: RequestInit = {},
): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = await authorization(supabase)
  if (token) headers.set('Authorization', token)
  return fetch(`${BASE_PATH}/api/admin${path}`, { ...init, headers })
}
