import createClient, { type Client } from 'openapi-fetch'
import type { components, paths } from './api-types'

// The API, typed from FastAPI's OpenAPI document (api-types.ts, `npm run gen:api`). Paths are
// the full ones ('/recipes/api/...'), as FastAPI serves them.

export type Schemas = components['schemas']
export type Api = Client<paths>

// openapi-fetch builds a Request and hands it to `fetch`. This one keeps the path as it is
// (Node's Request, on the server and in tests, wants an absolute URL) and the init as given,
// so `fetch` is called with (path, init) as the app always has, looked up on each call.
class ApiRequest {
  readonly url: string
  readonly method: string
  readonly headers: Headers
  readonly signal: AbortSignal | null
  readonly init: RequestInit

  constructor(url: string, init: RequestInit = {}) {
    this.url = url
    this.method = init.method ?? 'GET'
    this.headers = new Headers(init.headers)
    this.signal = init.signal ?? null
    this.init = init
  }
}

function sameOriginFetch(request: Request): Promise<Response> {
  const { url, init, headers } = request as unknown as ApiRequest
  return globalThis.fetch(url, { ...init, headers })
}

export function apiClient(): Api {
  return createClient<paths>({
    Request: ApiRequest as unknown as typeof Request,
    fetch: sameOriginFetch,
  })
}

/** The Reader's pages, the demo and the Waitlist: no session. */
export const api = apiClient()

// The API's reason, in words. FastAPI's own validation errors send `detail` as a list
// ([{ msg, loc, ... }]): the first one's `msg` beats a bare "HTTP 422".
export function errorText(body: unknown, status: number): string {
  const detail = errorField(body, 'detail')
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    const first: unknown = detail[0]
    const msg = first && typeof first === 'object' ? (first as { msg?: unknown }).msg : undefined
    if (typeof msg === 'string' && msg) return msg.replace(/^Value error, /, '')
  }
  return `HTTP ${status}`
}

/** One field of a refusal's body (`reasons`, `suggestion`...), which may not be JSON at all. */
export function errorField(body: unknown, key: string): unknown {
  return body && typeof body === 'object' ? (body as Record<string, unknown>)[key] : undefined
}

type Result<T> = { data?: T; error?: unknown; response: Response }

/** The reply's data, or an Error with the API's reason in words. */
export async function ok<T>(call: Promise<Result<T>>): Promise<T> {
  const { data, error, response } = await call
  if (!response.ok) throw new Error(errorText(error, response.status))
  return data as T
}
