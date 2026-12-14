import { queryOptions } from '@tanstack/react-query'
import type { Schemas } from './api'
import { queryKeys } from './queryKeys'

// Who's signed in, as FastAPI says (`/kitchen/me`): one query, `['me']`, for the Reader pages'
// header (account.ts) and every Kitchen page (admin/useAuthor.ts), so a page that shows both asks
// once. The answer is kept as FastAPI gave it, refusals too; each reads what it needs. supabase-js
// and the Kitchen's API are loaded only when it's asked, so a Reader without a session never
// downloads them.

export type MeAnswer =
  | { status: 200; me: Schemas['Me'] }
  | { status: number; me?: undefined; body: unknown }

export async function loadMe(): Promise<MeAnswer> {
  const [{ getSupabase }, { adminFetch }] = await Promise.all([import('./admin/supabase'), import('./admin/adminApi')])
  const supabase = await getSupabase()
  const response = await adminFetch(supabase, '/me')
  const body: unknown = await response.json().catch(() => undefined)
  if (response.ok) return { status: 200, me: body as Schemas['Me'] }
  return { status: response.status, body }
}

// Within half a minute of a welcome another page reuses it rather than asking again. A refusal
// (or any answer but 200) is never reused: the Author may have signed in since (finished TOTP,
// say), so every page that wants it asks again, a Kitchen page as soon as its session is ready.
export const ME_STALE_MS = 30_000

export const meQuery = () =>
  queryOptions({
    queryKey: queryKeys.me,
    queryFn: loadMe,
    staleTime: (query) => (query.state.data?.status === 200 ? ME_STALE_MS : 0),
  })
