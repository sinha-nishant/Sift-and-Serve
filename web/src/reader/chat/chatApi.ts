import type { Schemas } from '../../api'
import { errorText } from '../../api'
import { hasAuthorSession } from '../../account'
import { BASE_PATH } from '../../basePath'

// Recipe chat's JSON routes (spec-reader-chat §5.2): `chat/config` for everyone, and a signed-in
// person's chat (GET) and Start over (DELETE). They are Reader routes, not the Kitchen's, so a
// small `sessionFetch` adds the Supabase session's token when this browser holds one: Readers
// without a session never load supabase-js (as `RecipePage`'s `canEdit` does).

export type ChatConfig = Schemas['ChatAvailability']
export type SavedChat = Schemas['ChatMessages']

/** A refused token (§5.1): the panel shows `detail` in place of the message box. */
export type Refused = { kind: 'refused'; detail: string }

export function chatPath(slug: string, rest = ''): string {
  return `${BASE_PATH}/api/recipes/${encodeURIComponent(slug)}/chat${rest}`
}

/** The session's `Authorization` header value, or undefined for a Reader without a session. */
export async function sessionToken(): Promise<string | undefined> {
  if (!hasAuthorSession()) return undefined
  const { getSupabase } = await import('../../admin/supabase')
  const supabase = await getSupabase()
  const { data } = await supabase.auth.getSession()
  return data.session ? `Bearer ${data.session.access_token}` : undefined
}

export async function sessionFetch(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers)
  const token = await sessionToken()
  if (token) headers.set('Authorization', token)
  return fetch(path, { ...init, headers })
}

async function detailOf(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => undefined)
  return errorText(body, response.status)
}

function refusedToken(response: Response): boolean {
  return response.status === 401 || response.status === 403
}

/** Whether chat shows here, and the day's count; a refused token is the refused state. */
export async function fetchConfig(
  slug: string,
  signal?: AbortSignal,
): Promise<{ kind: 'config'; config: ChatConfig } | Refused> {
  const response = await sessionFetch(chatPath(slug, '/config'), { signal })
  if (refusedToken(response)) return { kind: 'refused', detail: await detailOf(response) }
  if (!response.ok) throw new Error(await detailOf(response))
  const config = (await response.json()) as ChatConfig
  return { kind: 'config', config }
}

/** A signed-in person's open chat; 404 is no chat (or one whose first call failed). */
export async function fetchChat(
  slug: string,
  signal?: AbortSignal,
): Promise<{ kind: 'chat'; chat: SavedChat } | { kind: 'none' } | Refused> {
  const response = await sessionFetch(chatPath(slug), { signal })
  if (response.status === 404) return { kind: 'none' }
  if (refusedToken(response)) return { kind: 'refused', detail: await detailOf(response) }
  if (!response.ok) throw new Error(await detailOf(response))
  return { kind: 'chat', chat: (await response.json()) as SavedChat }
}

/** Start over for a signed-in person: the open chat is cleared (204 also when there was none). */
export async function deleteChat(slug: string): Promise<void> {
  const response = await sessionFetch(chatPath(slug), { method: 'DELETE' })
  if (!response.ok) throw new Error(await detailOf(response))
}
